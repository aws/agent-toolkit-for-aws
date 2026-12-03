"""Order the saved catalog for a shortlist cut: on a benchmark that measures the use case (or, for a
use case none measures, the general-knowledge one) when its scores cover the filtered models, on
relevance to the user's words otherwise.

Usage:
    python rank_by_proximity.py --catalog "${TMPDIR:-/tmp}/model-selection-catalog.json" --use-case <key>
        --term <word> [--term <word> ...] [--region <region>] [--source jumpstart|bedrock]
        [--top N] [--format markdown|json] [--no-search]
        [--priority accuracy|cost|latency|throughput] [--workload <workload>] [--cut-size N] [--max-parameters B]
        [--no-fine-tune] [--cut-file PATH]

Use case. `--use-case` is a key of references/use-case-benchmarks.md (`none` included). The boards
are that row's boards, in its order. No board measures the `none` use cases, so their row names
the general-knowledge board, which stands in for one, and the decision line says so. The `non_text`
row and the generation and speech rows name no board, so no benchmark orders their cut, and the cut
is in the recency order below, not the relevance order. Each board joins references/benchmarks/<board>.md to
model-ids.md through the exact JumpStart hub id or Bedrock model id. Source and size filters run
before coverage. A board covers this pool when at least MIN_SCORED records have a score,
regardless of the pool size. The first board that covers the pool orders the cut. The decision and
its counts describe the pool before version removal. They stay fixed for this run, even when
removals leave fewer than MIN_SCORED scored records. With no such board, no benchmark orders the
cut.

Ranked block (gate passed). The scored models come first, by score, high to low, the board named
in the output. Models without a score follow in the relevance order below; a
missing score never removes a model.

Relevance (gate not passed, and the unscored tail). Each `--term` is one domain word from the
user's own description ("financial", "chatbot", "coder"). For a hub model the script asks
SageMaker Hub Search for the cards that mention a term: one `Contains` clause per term over
HubContentName, HubContentDisplayName, HubContentSearchKeywords, and HubContentMarkdown (the full
model card), with no SortBy so the service's relevance order is kept.
For a Bedrock model, which has no card in the hub, the script scores
the `Description` cell of references/bedrock-model-facts.md (`card.facts.description`) with
BM25 over the filtered Bedrock models, same terms, whole words; the two relevance orders are
separate lists and are never compared with each other. Within each source: relevance rank
first (a model no term reaches goes after every hit), then newest `original_creation_time`
(JumpStart only; Bedrock has no date), then `model_name`. Terms are single words: the hub
matches whole analyzed words, so a phrase finds almost nothing while "chatbot" finds the
chat-tuned cards; generic words ("text", "model", "code") match most cards and say little.

Spread. The relevance order of each source is spread across providers, one model per provider in
turn, so a cut of six is six families rather than six sizes of one. A provider's first slot
shows a representative of the family: when its leader is in the `<=10b` bucket and a sibling of
the same relevance standing is larger, the sibling leads and the small one follows. That is the
only place size enters, and it chooses which member of one family to show first, never which
families. A sibling the terms do not reach never leads a family whose leader they reach. The
representative is a model the user's words found, or the family has none. The two sources are then
interleaved, one JumpStart then one Bedrock, so the cut shows both hosting routes; `--source`
gives one source alone when the user named a route or intent steering removed one.

Recency (a use case that names no board: `non_text`, and the generation and speech use cases). No
bundled benchmark measures a model that takes in or produces something other than text, and a card
that mentions the terms can be an old model's, so the unscored rows go newest first instead: within
each source, newest `original_creation_time`, then `model_name` (a record with no date goes by
name), spread across providers and interleaved as above, a family's representative before its
smallest. The cut then takes one model of each provider in turn, newest first where dated. The
terms still find cards (the Relevance column) but order nothing, the family's representative
included. A use case with a row in references/task-providers.md orders by task first (TASK_TIERS):
the rows whose hub task tag is one of the row's tasks from a provider it lists, then the task's
rows from other providers, then the rest, each part in the recency order, and the cut fills from
the first part before the next.

Superseded. After coverage, version removal compares models of the same provider, family, and
size, on either route: a newer version on Bedrock replaces an older one on the hub, and a newer
version on the hub replaces an older one on Bedrock, even when the older one is the only model of
its line on its route, with two exceptions. A newer minor version that only the hub serves is left
off for the newest version of its major on Bedrock, which runs on no instance of the user's
(MiniMax M2.5 on Bedrock stays; MiniMax-M2.7, on p5en alone, is left off, and the output names it
with its SageMaker instance). Another major version on the hub is a different model, not a newer
version of Bedrock's (Gemma 3 on Bedrock stays beside Gemma 4 on the hub). Family names exclude
version numbers, sizes, release dates, and variant words (Instruct, IT, Chat, Thinking, HF, Neuron,
and precision labels such as FP8, BF16, NVFP4). Modality words (Vision, VL) and Base stay in the
family. A version glued to a letter reads as one in a model that generates text (Kimi K3.1,
MiniMax M2.5), not in a vision model, where it names a scale (EfficientNet B7); a v-version is the
model's own even after another number (Llama 3.3 Nemotron Super 49B V1.5); a plain number of 10 or
more counts layers, not a version (ResNet 152). A release date refines its version on one route
(DeepSeek-V4-Flash, then DeepSeek-V4-Flash-0731, then DeepSeek-V4.1-Flash); across routes only the
version counts, since the routes name one release differently. A tuned model only gives way to a
newer tuned model; a name with no tuning word counts as tuned unless it says Base, a model of
its version, release date included, says Instruct (Meta Llama 3.1 8B beside Llama-3.1-8B-Instruct
is a base model; Qwen3-32B beside the later Qwen3-30B-A3B-Instruct-2507 is not), or it marks its
version with v where the family's tuned models are Instruct-v (Mixtral-8x22B V1).
Qwen3.8 27B is the tuned successor of Qwen2.5 32B Instruct. Only one version stays, whatever the
two versions score, so the shortlist never shows two versions of one model. When the
removed version had a score on the ordering board and the newer one has none, the newer one takes
its predecessor's place in the order (`inherited_scores`): its row carries that score with
`score_from` naming the predecessor, and its cut tag reads "newest version of <predecessor>, which
holds the <dimension>", so a line the board has not caught up with is still recommended. Two
stated sizes match when their ratio is at most SAME_SIZE_RATIO (7B and 8B) and both state an
active count or neither does: a 35B-A3B mixture of experts is not a version of a 27B dense model.
Two unstated sizes match when their size buckets match (Nova Lite
and Nova 2 Lite) or the catalog has no size for one of them. A stated version is newer than no
version on one route. Trailing zeros change nothing
(Nova 2.0 Lite is Nova 2 Lite). Release dates (Mistral Large 24.07) and generation numbers
(Mistral Large 3) do not compare. The output names each removed model and its replacement, and
the replacement's route (`superseded_by_source`) when it is the other one.
The agent records these removals as `dominated`.

Cut. The script picks the shortlist, so the agent never replaces it from memory: 5 models when a
board orders the pool, 8 when none does (`--cut-size` changes the number). The picks, one per
model (a model on both routes is one pick), each tagged with how it was picked, the dimension it
wins or, for the rest, its place in the fill order: the highest
score; the highest score among per-token (Bedrock) options; the highest score at 10B parameters
or fewer (the size bucket, or the size the name states when the catalog has none); the highest
score among models SageMaker can fine-tune; then the next-highest scores, a new provider first;
then unscored models in the relevance order, a new provider first. The per-token and the
fine-tunable dimensions hold on one route, so a pick with one of them that is on both routes also
gets `route_dimensions`: that dimension for its own route, and for the other route its standing by
score among the cut's rows of that table (`highest ... among the per-hour rows in this list`,
`next-highest ...`, or unscored), the basis of its row's reason there; the printed cut shows it as
`its per-hour row: ...`. The terms add no pick to a
board's cut, whether the board measures the use case or stands in for one: a card whose sample
prompt mentions the terms is weaker evidence than its score (`relevance_picks` in main).
With no board the whole cut is the relevance order, a new provider first, or the recency order
for a use case that names no board. `--priority accuracy`
(the default) puts the highest score first, then the highest Bedrock score (always, so the most
accurate per-token option stays whichever route leads), then each route's cost trade-off pick
(below): a near-top model at a fraction of the most accurate one's cost.
`--priority cost` puts each route's measured cost pick first, then each route's cost trade-off
pick; `latency` and `throughput` put the measured pick and the trade-off pick of that goal first.
When no model of a route is within the tolerance, its trade-off pick takes its measured pick's place.
The routes take turns, per-token before per-hour (Bedrock's cost pick, SageMaker's cost pick,
Bedrock's knee, SageMaker's knee), so neither route's second pick comes before the other's first
and a full cut never leaves one route without its pick for the goal. The small-size pick (a per-hour model at 10B parameters or fewer, small standing in for a
cheap or fast instance) is a fallback: it is taken only when the order's per-hour measured picks found no measured model. The per-token route has its own
Pareto front of score against the published price per 1K tokens, the input and output rates
blended at BEDROCK_INPUT_SHARE (three input tokens to one output), read with the pricing skill's
get_inference_prices.py; the two routes' fronts are never compared, since per-token and per-hour
prices meet only at the user's volume. For `latency`, the per-token route's pick is the
fastest-ranked model within the tolerance in references/bedrock-latency-rank.md, a rank by time
to the first token (TTFT) with no times in it (a Bedrock model not listed has no latency rank):
the Pareto front compares models, so the
rank is enough for it, but a knee needs the gaps, so the per-token route has no latency trade-off
pick. The per-token pick (the highest score among Bedrock models) stands in only when no Bedrock
model is priced (cost) or ranked (latency); the accuracy order always takes it, and so does the
throughput order, which measures the per-hour route alone. A measured or priced pick of a model on both routes that the cut
already lists on its other route's row stays on that pick: that row's basis (`route_dimensions`)
becomes the pick's tag, and a per-hour pick's `instance_type` joins it. The per-hour picks read the Hub's hosting benchmarks
(`card.hub_document.hosting_benchmarks`) of the `--workload` the agent names, per instance type
that workload's entry, else its `general` one, for every scored per-hour model with a measurement,
at the concurrency most of them were measured at (a measurement with one user and one with five do
not compare). Each model stands on its best instance type for the goal: the lowest time to the
first token, the most output tokens a second on one instance (concurrency times tokens a second per
user), or the lowest hourly price over those tokens an hour, per 1K output tokens, with the hourly
prices of the pricing skill's get_inference_prices.py for the region. On the Pareto front of score
against the goal (the models no other model matches or beats on both), the measured pick is the
best on the goal within MEASURED_SCORE_TOLERANCE points of its own route's highest score (a top
model on the other route never sets the bar; when the pick stands more than the tolerance below
the pool's best on the other route, its tag says how far), and the
trade-off pick is the knee: the front model that gains the most on the goal, in log terms, per
score point it gives up against the front's most accurate model, at most KNEE_MAX_SCORE_GAP points
below its route's highest score (a model further down is a different tier, not a trade-off). Ties go to the higher score, then
the model id. A pick carries the `instance_type` it stands on, and its tag names the measurement.
Without --workload, or with no measured model, the small-size pick stands in, inferred from the
size bucket, and `measured_note` says so; the per-token pick is inferred from the route, not
measured. `--cut-file` writes the cut with the catalog's hub,
region, and constraints; build_shortlist_table.py refuses a model that is not in it unless the
user named that model (`--named`). `--max-parameters` is a size ceiling the user stated: before
older versions leave, it drops the per-hour models whose stated size is over it and keeps the
per-token ones, which run on no instance of the user's. Before either, a hub record whose document
says the base model is not hostable and whose model has no Bedrock record in the pool leaves the
pool on every path (apply_hosting_filter): nothing can evaluate or deploy that base model, and the
output's last line names it. The same record with a Bedrock twin in the pool stays as that per-token
row; under --source jumpstart the twin is not in the pool, so the record leaves too. The cut file
lists the records over the ceiling in `size_ceiling.removed`, and build_shortlist_table.py gives
them no row.

Fine-tunable rows. The cut keeps FINE_TUNABLE_ROWS models SageMaker can fine-tune when the filtered
pool holds them, the pinned SageMaker models counting toward them, unless --no-fine-tune says the
user ruled fine-tuning out: then the cut adds no fine-tunable pick, and the pins still show, as the
two models the evaluation is known to work with. While fewer are in the cut (a coding or finance board that scores
Bedrock models only, or a filter that drops the pins), the last pick SageMaker cannot fine-tune
gives its place to the fine-tunable model with the highest score on the first of the use case's
boards that scores one (MMLU-Pro closes every row that names a board), else to the first in the relevance order (the
newest, for a use case that names no board); its
tag ends "among models SageMaker can fine-tune". Each pick carries `fine_tunable`, counted as the
rule counts it (the same model's record on the other route included), and the printed cut names
those picks on one `SageMaker can fine-tune` line.

Pins. A pinned SageMaker model names one exact model: version removal never drops it, and the other
versions of its family and size give way to it, a newer one included. Those removals carry
`held_for_pin` and print on their own line, never as "an older version"; overview.md tells the agent
not to tell the user a model is pinned.

Prioritized rows. references/prioritized-models.md lists Bedrock candidates and pinned
SageMaker models. Of the candidates in the filtered pool, up to MAX_PRIORITIZED_BEDROCK join the
cut, each from another provider, group 1 before group 2, and within a group by their score on the first
of PRIORITIZED_BOARDS that scores them (Humanity's Last Exam, then GPQA Diamond), then by relevance; every pinned model in the
pool joins in the file's order. They carry their own tags (`prioritized` in the cut). The regular picks keep their places; the shortlist holds at
most SHORTLIST_SIZE_UNRANKED models (or --cut-size, when larger), so past that the regular picks
give up their last places. In the cut, the Bedrock rows follow the first regular pick with a
per-token row, and the pinned rows, models SageMaker can fine-tune, stand where the cut's
fine-tunable pick would: right after the dimension picks the priority puts first, so
build_shortlist_table.py, which lists the fine-tunable per-hour rows first, shows them after a
fine-tunable dimension pick (the best model at 10B or fewer) and ahead of the other rows. With a
cost priority, that script puts each table in the order of its cost cells instead. The regular picks
come from the pool without the prioritized rows. A "highest ..." standing in a regular pick's tag
thus counts them afterward (count_prioritized_in_standings). When a prioritized row of the
standing's scope has a higher score on the ordering board, the tag reads "next-highest ...". No
pick then claims a first place that another row of the list holds.

Output. markdown (default): a decision line (the use case, for `none` that the general-knowledge
board stands in, how many filtered models each of its boards scores, and the board that orders the
cut or `none`), a table of rank, model_name, source, model_id,
score (on the ordering board, or `—`), relevance (the Hub Search or BM25 rank, or `none`),
created, one line naming the order and the terms, and the cut. json: {"use_case", "decision", "order", "terms",
"relevance_hits", "relevance_note", "rows", "cut", "cut_size", "priority", "superseded",
"size_ceiling", "measured_note", "price_note"}; price_note says which cost picks a Price List that could
not be read left out (null when every read worked); relevance_note says how many cards mention the terms when a board's cut takes no
pick from them, and is null otherwise. --top N prints the first N rows.

Exit 1 with one `Error:` line on stderr for a compact index in place of the catalog, an
unreadable file, an unknown use-case key, no --term, a malformed bundled table, or a Search
failure (the caller may pass --no-search to order without hub relevance).

Dependencies: boto3 and botocore at or above search_deployable_models.MINIMUM_SDK_VERSION for
HubContent Search; shortlist_tables.py and search_deployable_models.py next to this script, and
get_inference_prices.py and price_list.py of the pricing skill (`pricing:GetProducts` and
`pricing:GetAttributeValues`, and `bedrock:GetFoundationModel` to name a Bedrock model, all read-only)
for the cost picks of both routes.
"""

import argparse
import html
import json
import math
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import boto3
import botocore.exceptions

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# The pricing skill's scripts read the hourly price of an instance type for the measured cost pick.
sys.path.insert(1, str(Path(__file__).resolve().parents[2] / "pricing" / "scripts"))

from get_catalog import model_groups  # noqa: E402
from get_inference_prices import (  # noqa: E402
    DEFAULT_HOURS_PER_MONTH,
    PriceNames,
    load_name_table,
    price_bedrock_model,
    price_instance_type,
)
from hub_model_facts import GENERAL_WORKLOAD, WORKLOADS  # noqa: E402
from price_list import make_client  # noqa: E402
from search_deployable_models import UnsupportedSdkError, validate_sdk_versions  # noqa: E402
from shortlist_tables import (  # noqa: E402
    NO_USE_CASE,
    load_bedrock_latency_rank,
    load_boards,
    load_identities,
    load_prioritized,
    load_task_providers,
    load_use_cases,
)

JUMPSTART = "jumpstart"
BEDROCK = "bedrock"
SOURCES = (JUMPSTART, BEDROCK)
MIN_SCORED = 4
SEARCH_TEXT_FIELDS = (
    "HubContentName",
    "HubContentDisplayName",
    "HubContentSearchKeywords",
    "HubContentMarkdown",
)
SEARCH_PAGE_SIZE = 100
MAX_TERMS = 3
BM25_K1 = 1.5
BM25_B = 0.75
WORD = re.compile(r"[a-z0-9]+")
SHORTLIST_SIZE_RANKED = 5
SHORTLIST_SIZE_UNRANKED = 8
MAX_PRIORITIZED_BEDROCK = 2
# The boards that choose among the prioritized Bedrock candidates, in order. No use case names
# them, so they never order the regular picks.
PRIORITIZED_BOARDS = ("hle", "gpqa_diamond")
MAX_RELEVANCE_PICKS = 2
PRIORITIES = ("accuracy", "cost", "latency", "throughput")
# The cut's first picks, in the order the user's priority puts them. A key names how the pick is
# chosen and which route it draws from: a `_sagemaker` key ranks per-hour (hub) rows only, a `_bedrock`
# key per-token rows only, and `accuracy` (the pool's highest score) either. `top_score_bedrock` is the
# highest score among Bedrock models (per-token billing, not a measured cost), `size_sagemaker` the
# highest per-hour score at 10B parameters or fewer, `tune_sagemaker` the highest among models
# SageMaker can fine-tune. The `measured_*` and `knee_*` picks read the Hub's hosting benchmarks of
# the user's --workload (per-hour) or the published prices and the latency rank (per-token) and come
# first for their goal. The routes take turns, per-token first, each fallback right after the pick
# it stands in for, so neither route's second pick comes before the other's first; a model on both
# routes takes one place and keeps both routes' bases (attach_measurement). `size_sagemaker` stands
# in only when the order's per-hour measured picks found no measured model, and `top_score_bedrock`
# (outside the accuracy and throughput orders, which always take it) only when its Bedrock picks found
# no priced or ranked model.
PRIORITY_ORDER = {
    # Accuracy keeps the highest score first, then the highest Bedrock score (the most accurate per-token
    # option, whichever route leads), then each route's trade-off pick for cost: the knee of score
    # against cost on that route's Pareto front, a near-top model at a fraction of the cost.
    "accuracy": (
        "accuracy",
        "top_score_bedrock",
        "knee_cost_bedrock",
        "knee_cost_sagemaker",
        "size_sagemaker",
        "tune_sagemaker",
    ),
    "cost": (
        "measured_cost_bedrock",
        "top_score_bedrock",
        "measured_cost_sagemaker",
        "size_sagemaker",
        "knee_cost_bedrock",
        "knee_cost_sagemaker",
        "accuracy",
        "tune_sagemaker",
    ),
    "latency": (
        "measured_latency_bedrock",
        "top_score_bedrock",
        "measured_latency_sagemaker",
        "size_sagemaker",
        "knee_latency_sagemaker",
        "accuracy",
        "tune_sagemaker",
    ),
    "throughput": (
        "top_score_bedrock",
        "measured_throughput_sagemaker",
        "size_sagemaker",
        "knee_throughput_sagemaker",
        "accuracy",
        "tune_sagemaker",
    ),
}
# The Bedrock cost picks replace the per-token pick: `top_score_bedrock` only stands in for an order whose
# Bedrock picks found no priced (or ranked) Bedrock model, except in accuracy, which always takes it.
BEDROCK_COST_PICKS = ("measured_cost_bedrock", "knee_cost_bedrock")
# The per-token latency pick reads references/bedrock-latency-rank.md, a rank with no times, so it
# has a measured pick on the Pareto front (which compares models) but no knee (which needs the gaps).
BEDROCK_LATENCY_PICKS = ("measured_latency_bedrock",)
BEDROCK_PICKS = BEDROCK_COST_PICKS + BEDROCK_LATENCY_PICKS
# A Bedrock model's price per 1K tokens on its Pareto front blends its input and output rates at this
# input share (three input tokens to one output token), a typical prompt-heavy request.
BEDROCK_INPUT_SHARE = Decimal("0.75")
# A measured pick is the best on the goal among one route's models within this many points of that
# route's highest score, about a benchmark's noise, so it gives up next to no accuracy on its route.
MEASURED_SCORE_TOLERANCE = 3
# The least score gap the knee divides by, so a model a hair below the most accurate one does not win
# on a near-zero denominator.
KNEE_MIN_SCORE_GAP = 0.5
# A trade-off pick stands at most this many points below its route's highest score. A model further
# down is a different tier, not a trade-off: the cut gains no option worth its place from it.
KNEE_MAX_SCORE_GAP = 10
SECONDS_PER_HOUR = 3600
# How a dimension tag names a board: plain words, never the benchmark or its source. Every board of
# references/use-case-benchmarks.md has one.
BOARD_WORDS = {
    "mmlu_pro": "general-knowledge",
    "swe_bench_pro_v2": "coding",
    "swe_clar": "coding",
    "o11y_bench": "observability",
    "dayjob_finance": "finance-task",
    "dayjob_healthcare": "healthcare-task",
}
# Words that name a tuning or a build of one model rather than another model. A modality word
# (vision, vl) stays in the family: a text model and a vision model of one family and size are
# two choices, so neither supersedes the other. Base stays in the family too: a base model is
# another choice than its tuned release.
TUNED_WORDS = frozenset({"instruct", "it", "chat", "thinking"})
# Precision and packaging labels: an NVFP4 or FP8 build is the same model, never another version.
PRECISION_WORDS = frozenset(
    {
        "gptq",
        "awq",
        "fp4",
        "fp8",
        "fp16",
        "bf16",
        "nvfp4",
        "mxfp4",
        "int4",
        "int8",
        "w4a16",
        "w8a8",
        "gguf",
        "mlx",
        "block",
    }
)
VARIANT_WORDS = TUNED_WORDS | PRECISION_WORDS | {"hf", "neuron"}
SIZE_TOKEN = re.compile(r"^(?:\d+(?:\.\d+)?[bmk]|\d+x\d+(?:\.\d+)?b|[ae]\d+(?:\.\d+)?b)$")
# Total parameters a name states (70b, 8x7b, 500m, Gemma's e4b); an active count (a3b) is not one.
PARAMETERS_TOKEN = re.compile(r"^(?:(\d+)x)?e?(\d+(?:\.\d+)?)([bm])$")
# The active parameters a mixture-of-experts name states (the a3b of Qwen3.6-35B-A3B).
ACTIVE_TOKEN = re.compile(r"^a(\d+(?:\.\d+)?)b$")
VERSION_TOKEN = re.compile(r"^v?(\d+(?:\.\d+)*)$")
# A version a name marks with v (DeepSeek-V4, Nemotron Super 49B V1.5). It is the model's own version
# even when another number comes first: the 3.3 of Llama 3.3 Nemotron Super names the base model.
V_VERSION = re.compile(r"^v\d+(?:\.\d+)*$")
# A plain number of 10 or more counts layers or a size (ResNet 50, VGG 16, DenseNet 121), not a version.
PLAIN_VERSION_BELOW = 10
# A version whose first part is 20 or more is a release date (24.07, 2407, 0528), not a generation;
# a date and a generation number do not compare (Mistral Large 24.07 is older than Mistral Large 3).
DATE_VERSION_FROM = 20
# Two stated sizes are one size when the larger is at most this multiple of the smaller (7B and 8B, 30B and 35B).
SAME_SIZE_RATIO = 1.5
# A family word glued to its version (qwen3.8, llama3): split it. A v-version (v4, v1.5) stays whole,
# and so does a token that goes on after its digits (a3b, e4b, t2v).
GLUED_VERSION = re.compile(r"\b(?!v\d)([a-z]{3,})(\d+(?:\.\d+)*)\b")
# A single letter glued to a version (kimi k3.1, minimax m2.5, deepseek r1) is a version only in a model
# that generates text; in a vision model a letter and a number name a scale (EfficientNet B7, EfficientDet D5).
LETTER_VERSION = re.compile(r"\b(?!v\d)([a-z]+)(\d+(?:\.\d+)*)\b")
TEXT_GENERATION_TASKS = frozenset({"text generation", "image-text-to-text"})
REFERENCES_PATH = Path(__file__).resolve().parent.parent / "references"
RELEVANCE_TEXT = (
    "within each source, relevance of the model's card to your terms (Hub Search for SageMaker, "
    "the description in the Bedrock facts table for Bedrock), then newest, then name; one model per provider "
    "in turn, a family's representative before its smallest; SageMaker and Bedrock interleaved."
)
RELEVANCE_ORDER_TEXT = "Order: " + RELEVANCE_TEXT + " No benchmark ranks these models."
RECENCY_TEXT = (
    "within each source, newest first, then name (a model the catalog gives no date goes by name); "
    "one model per provider in turn, a family's representative before its smallest, so the list shows several "
    "providers; SageMaker and Bedrock interleaved. No benchmark measures this use case, so none ranks these "
    "models, and a card that mentions the terms does not move a model up."
)
RECENCY_ORDER_TEXT = "Order: " + RECENCY_TEXT
# A use case with a row in references/task-providers.md: the order's three parts, in turn.
TASK_TIERS = ("listed", "task", "rest")
TASK_ORDER_TEXT = (
    "Order: first the models for the task (hub task {tasks}) from the providers references/task-providers.md "
    "lists for it, then the task's models from other providers, then the rest; each part "
    + RECENCY_TEXT
)
# The cut's fill tags of each part, a new provider first: (new provider, any provider).
TASK_FILL_TAGS = {
    "listed": (
        "for the task, from a provider this skill lists for it, in the recency order, a new provider; "
        "no benchmark measures this use case",
        "for the task, from a provider this skill lists for it, in the recency order; "
        "no benchmark measures this use case",
    ),
    "task": (
        "for the task, in the recency order, a new provider; no benchmark measures this use case",
        "for the task, in the recency order; no benchmark measures this use case",
    ),
    "rest": (
        "in the recency order, a new provider; no benchmark measures this use case",
        "in the recency order; no benchmark measures this use case",
    ),
}


def validate_catalog(catalog):
    if not isinstance(catalog, dict) or not isinstance(catalog.get("candidates"), list):
        raise ValueError("Use the full catalog written with --output-file, not the compact index")
    for record in catalog["candidates"]:
        if (
            not isinstance(record, dict)
            or record.get("source") not in SOURCES
            or not record.get("model_id")
        ):
            raise ValueError("The catalog has a record without a source or model id")


# ---- relevance ---------------------------------------------------------------------------------


def search_expression(hub_name, terms):
    """The Hub Search expression for the terms: hub, type, and one
    `Contains` per term over the four text fields, OR-ed."""
    return {
        "Filters": [
            {"Name": "HubName", "Operator": "Equals", "Value": hub_name},
            {"Name": "HubContentType", "Operator": "Equals", "Value": "Model"},
        ],
        "SubExpressions": [
            {
                "Operator": "Or",
                "Filters": [
                    {"Name": field, "Operator": "Contains", "Value": term}
                    for term in terms
                    for field in SEARCH_TEXT_FIELDS
                ],
            }
        ],
    }


def search_relevance(sm_client, hub_name, terms):
    """{hub model id: rank} in the service's relevance order, every page, first version of a model wins."""
    ranks: Dict[str, Any] = {}
    params = {
        "Resource": "HubContent",
        "SearchExpression": search_expression(hub_name, terms),
        "MaxResults": SEARCH_PAGE_SIZE,
    }
    while True:
        response = sm_client.search(**params)
        for result in response.get("Results", []):
            content = result.get("HubContent") or {}
            name = content.get("HubContentName")
            if name and name not in ranks:
                ranks[name] = len(ranks) + 1
        token = response.get("NextToken")
        if not token:
            return ranks
        params = {**params, "NextToken": token}


def clean_terms(terms):
    cleaned = []
    for term in terms:
        for word in str(term).split():
            word = word.strip().lower()
            if word and word not in cleaned:
                cleaned.append(word)
    if not cleaned:
        raise ValueError(
            "--term has no words; pass 1 to 3 single domain words from the user's description"
        )
    return cleaned[:MAX_TERMS]


def tokens(text):
    return WORD.findall((text or "").lower())


def bm25_relevance(documents, terms):
    """{id: rank} of the documents a term reaches, by BM25 (k1=1.5, b=0.75) over this corpus
    alone, whole lower-case words; ties by id. A document no term reaches has no rank."""
    bags = {key: Counter(tokens(text)) for key, text in documents.items()}
    if not bags:
        return {}
    average = sum(sum(bag.values()) for bag in bags.values()) / len(bags)
    frequency = Counter(term for bag in bags.values() for term in terms if term in bag)
    scores = {}
    for key, bag in bags.items():
        length = sum(bag.values())
        score = 0.0
        for term in terms:
            count = bag.get(term, 0)
            if not count:
                continue
            idf = math.log(1 + (len(bags) - frequency[term] + 0.5) / (frequency[term] + 0.5))
            norm = count + BM25_K1 * (1 - BM25_B + BM25_B * length / average) if average else count
            score += idf * count * (BM25_K1 + 1) / norm
        if score > 0:
            scores[key] = score
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    return {key: position for position, key in enumerate(ordered, start=1)}


def bedrock_relevance(catalog, terms):
    """BM25 ranks of the catalog's Bedrock records over their facts-table descriptions."""
    documents = {
        record["model_id"]: ((record.get("card") or {}).get("facts") or {}).get("description") or ""
        for record in catalog["candidates"]
        if record["source"] == BEDROCK
    }
    return bm25_relevance(documents, terms)


# ---- benchmark coverage ----------------------------------------------------------------------


def coverage(records, boards):
    """Select the first board with at least MIN_SCORED scored records.

    Counts describe the supplied records. The caller freezes this decision before version
    removal. `board` and `title` are None when no board covers the pool.
    """
    eligible = len(records)
    decision: Dict[str, Any] = {"boards": [], "board": None, "title": None, "scores": {}}
    for board in boards:
        found = {
            r["model_id"]: board.scores[r["model_id"]]
            for r in records
            if r["model_id"] in board.scores
        }
        covers = len(found) >= MIN_SCORED
        decision["boards"].append(
            {
                "board": board.key,
                "title": board.title,
                "scored": len(found),
                "eligible": eligible,
                "covers": covers,
            }
        )
        if covers and decision["board"] is None:
            decision.update({"board": board.key, "title": board.title, "scores": found})
    return decision


# ---- order -----------------------------------------------------------------------------------


def _age(created):
    if not created:
        return math.inf
    try:
        return -datetime.fromisoformat(str(created).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return math.inf


def family_key(provider):
    """One key for the spellings of a provider across the hub and Bedrock (`mistralai`,
    `Mistral AI`, `deepseek-ai`, `DeepSeek`): lower case, letters and digits only, a trailing
    `ai` dropped."""
    key = re.sub(r"[^a-z0-9]", "", (provider or "").lower())
    return key[:-2] if key.endswith("ai") and len(key) > 4 else key


def rows_for(records, relevance, scores, inherited=None):
    """One row per record. `inherited` maps a model id to (score, predecessor name) for a newest
    version that stands where its scored predecessor stood (inherited_scores); the row carries that
    score and names the predecessor in `score_from`."""
    rows = []
    for record in records:
        card = record.get("card") or {}
        score, score_from = scores.get(record["model_id"]), None
        if score is None and inherited and record["model_id"] in inherited:
            score, score_from = inherited[record["model_id"]]
        rows.append(
            {
                "model_name": record.get("model_name") or record["model_id"],
                "source": record["source"],
                "model_id": record["model_id"],
                "score": score,
                "score_from": score_from,
                "relevance": relevance.get(record["model_id"]),
                "provider": family_key(record.get("provider")),
                "size_bucket": record.get("size_bucket") or "unknown",
                "created": card.get("original_creation_time"),
                "fine_tunable": record.get("fine_tunable"),
                # The hub's task tags; a Bedrock record's come from its facts row.
                "tasks": [
                    str(task).lower()
                    for task in card.get("tasks") or (card.get("facts") or {}).get("tasks") or []
                ],
            }
        )
    return rows


def hostable_index(catalog):
    """{(source, model id): hostable} for the hub records whose document says whether an instance
    hosts the base model (None when unread). A customization-only record has no per-hour row."""
    return {
        (record["source"], record["model_id"]): (
            (record.get("card") or {}).get("hub_document") or {}
        ).get("hostable")
        for record in catalog["candidates"]
        if record["source"] == JUMPSTART
    }


def measured_index(catalog, workload):
    """{model id: [(instance type, entry), ...]} of each hub record's hosting benchmarks for
    `workload`: per instance type the entry of that workload, else its `general` entry (a config
    whose name names no workload). Empty without a workload."""
    if workload is None:
        return {}
    index = {}
    for record in catalog["candidates"]:
        if record["source"] != JUMPSTART:
            continue
        benchmarks = ((record.get("card") or {}).get("hub_document") or {}).get(
            "hosting_benchmarks"
        ) or {}
        entries = [
            (instance_type, by_workload.get(workload) or by_workload.get(GENERAL_WORKLOAD))
            for instance_type, by_workload in sorted(benchmarks.items())
            if isinstance(by_workload, dict)
        ]
        entries = [(instance_type, entry) for instance_type, entry in entries if entry]
        if entries:
            index[record["model_id"]] = entries
    return index


def measured_candidates(rows, measured):
    """The scored per-hour rows with a measurement, in score order."""
    return [
        row
        for row in rows
        if row["score"] is not None and row["source"] == JUMPSTART and row["model_id"] in measured
    ]


def read_hourly_prices(session, region, instance_types):
    """{instance type: hourly USD as Decimal} of the types the Price List prices in `region`."""
    client = make_client(session)
    pricing_args = argparse.Namespace(hours_per_month=DEFAULT_HOURS_PER_MONTH)
    prices = {}
    for instance_type in sorted(instance_types):
        entry = price_instance_type(client, region, instance_type, pricing_args)
        if entry["status"] == "priced":
            prices[instance_type] = Decimal(entry["rate"]["usd"])
    return prices


def read_bedrock_prices(session, region, records):
    """{model id: (USD per 1K input tokens, USD per 1K output tokens)} of the Bedrock `records` the
    Price List prices on their own route in `region`, read with the pricing skill's lookup."""
    client = make_client(session)
    names = PriceNames(session, client)
    table = load_name_table()
    pricing_args = argparse.Namespace(
        input_tokens=None, output_tokens=None, units_per_month=None, unit=None
    )
    prices = {}
    for record in sorted(records, key=lambda record: record["model_id"]):
        entry = price_bedrock_model(
            client,
            region,
            record.get("invocation_id") or record["model_id"],
            table,
            pricing_args,
            names,
        )
        rates = entry.get("per_1k_tokens") or {}
        if entry.get("status") == "priced" and "input" in rates and "output" in rates:
            prices[record["model_id"]] = (Decimal(rates["input"]), Decimal(rates["output"]))
    return prices


def _speed(entry):
    return (
        Decimal(entry["throughput_tokens_per_second_per_user"]),
        Decimal(entry["ttft_seconds"]),
        entry["concurrency"],
    )


def shared_concurrency(candidates, measured):
    """The concurrency the most candidates were measured at (the higher one on a tie), or None: a
    measurement at 1 user and one at 5 users at once do not compare, so the picks read one of them.
    """
    counts = Counter(
        concurrency
        for row in candidates
        for concurrency in {entry["concurrency"] for _, entry in measured[row["model_id"]]}
    )
    return (
        max(counts, key=lambda concurrency: (counts[concurrency], concurrency)) if counts else None
    )


def _users(concurrency):
    return str(concurrency) + (" user" if concurrency == 1 else " users") + " at once"


# How each goal's pick names its measurement in its tag.
GOAL_LEADS = {
    "cost": "lowest estimated cost per 1K output tokens with one instance fully used",
    "latency": "fastest measured time to the first token",
    "throughput": "most measured output tokens a second on one instance",
}
GOAL_NOUNS = {
    "cost": "estimated cost",
    "latency": "time to the first token",
    "throughput": "output tokens a second",
}


def goal_points(candidates, measured, goal, concurrency, prices=None):
    """[(value, row, measurement text, instance type)]: each candidate's best instance type on `goal`
    among its measurements at `concurrency`, a lower value better (throughput is negated). Cost reads
    only the instance types `prices` holds."""
    points = []
    for row in candidates:
        best = None
        for instance_type, entry in measured[row["model_id"]]:
            if entry["concurrency"] != concurrency:
                continue
            per_user, ttft, users = _speed(entry)
            tokens_per_second = per_user * users
            if goal == "latency":
                value, text = (
                    ttft,
                    entry["ttft_seconds"] + " s to the first token on " + instance_type,
                )
            elif goal == "throughput":
                value, text = (
                    -tokens_per_second,
                    format(tokens_per_second.normalize(), "f")
                    + " output tokens a second on "
                    + instance_type,
                )
            else:
                hourly = (prices or {}).get(instance_type)
                if hourly is None or tokens_per_second <= 0:
                    continue
                value = hourly / (tokens_per_second * SECONDS_PER_HOUR) * 1000
                text = (
                    "about $"
                    + format(value.quantize(Decimal("0.00001")), "f")
                    + " per 1K output tokens on "
                    + instance_type
                    + " at $"
                    + format(hourly.normalize(), "f")
                    + " an hour"
                )
            text += " (Hub benchmark of its " + entry["config"] + " config)"
            if best is None or value < best[0]:
                best = (value, row, text, instance_type)
        if best is not None:
            points.append(best)
    return points


def pareto_front(points):
    """The points no other point matches or beats on both score and goal value, most accurate first:
    each later point is strictly better on the goal than every point before it. Ties go to the higher
    score, then the better value, then the model id, so the front never depends on the catalog's order.
    """
    front: List[Any] = []
    for point in sorted(
        points, key=lambda point: (-point[1]["score"], point[0], point[1]["model_id"])
    ):
        if not front or point[0] < front[-1][0]:
            front.append(point)
    return front


def knee_point(front, floor=None):
    """The front point after the first that gains the most on the goal, in log terms, per score point it
    gives up against the most accurate one (at least KNEE_MIN_SCORE_GAP points, so a near-tie does not
    divide by zero); the higher-scored one on a tie. With `floor` (knee_floor()), only a point scoring
    at least that much can be the knee. None with no such point."""
    candidates = [point for point in front[1:] if floor is None or point[1]["score"] >= floor]
    if not candidates:
        return None
    head = front[0]

    def gain(point):
        # Every value has one sign per goal (throughput is negated), so the log of its size compares.
        return (
            (math.log(abs(head[0])) - math.log(abs(point[0])))
            * (1 if head[0] > 0 else -1)
            / max(head[1]["score"] - point[1]["score"], KNEE_MIN_SCORE_GAP)
        )

    return max(candidates, key=gain)


def knee_floor(top_score):
    """The lowest score a trade-off pick may have: KNEE_MAX_SCORE_GAP below its route's `top_score`."""
    return None if top_score is None else top_score - KNEE_MAX_SCORE_GAP


def route_top(rows, source, hostable=None):
    """The highest-scored row of one route: a Bedrock record, or a hub record an endpoint can host
    (a customization-only record has no per-hour row). None when the route has no scored row."""
    return next(
        (
            row
            for row in rows
            if row["score"] is not None
            and row["source"] == source
            and (
                source == BEDROCK
                or (hostable or {}).get((row["source"], row["model_id"])) is not False
            )
        ),
        None,
    )


def pool_gap(row, pool_top):
    """For a pick measured against its own route's top: how far it stands below the pool's highest
    score when that model is on the other route and the gap is more than MEASURED_SCORE_TOLERANCE,
    so the tag never reads as near-best overall. Empty otherwise."""
    if pool_top is None or pool_top["source"] == row["source"]:
        return ""
    gap = pool_top["score"] - row["score"]
    if gap <= MEASURED_SCORE_TOLERANCE:
        return ""
    return (
        ", "
        + format(gap, ".1f")
        + " points below the best in the pool ("
        + pool_top["model_name"]
        + ")"
    )


def measured_picks(candidates, measured, words, top_score, prices=None, pool_top=None):
    """{"measured_<goal>_sagemaker" | "knee_<goal>_sagemaker": (row, dimension, instance type)} for each
    goal of GOAL_LEADS over `candidates` (measured_candidates), at their shared_concurrency, on the Pareto
    front of score against the goal. `measured_<goal>_sagemaker` is the front's best on the goal within MEASURED_SCORE_TOLERANCE
    points of `top_score`, the per-hour route's highest score (route_top); `knee_<goal>_sagemaker` is
    knee_point(). `pool_top` is the pool's highest-scored row, named in the tag by pool_gap(). Each
    value is (None, None, None) when there is no such point."""
    concurrency = shared_concurrency(candidates, measured)
    picks = {}
    for goal, lead in GOAL_LEADS.items():
        measured_key, knee_key = "measured_" + goal + "_sagemaker", "knee_" + goal + "_sagemaker"
        picks[measured_key] = picks[knee_key] = (None, None, None)
        if concurrency is None:
            continue
        front = pareto_front(goal_points(candidates, measured, goal, concurrency, prices))
        users = ", measured with " + _users(concurrency) + ": "
        within = [
            point
            for point in front
            if top_score is not None and point[1]["score"] >= top_score - MEASURED_SCORE_TOLERANCE
        ]
        if within:
            _, row, text, instance_type = within[-1]
            picks[measured_key] = (
                row,
                lead
                + " among per-hour models within "
                + str(MEASURED_SCORE_TOLERANCE)
                + " points of the highest per-hour "
                + words
                + " score"
                + pool_gap(row, pool_top)
                + users
                + text,
                instance_type,
            )
        knee = knee_point(front, floor=knee_floor(top_score))
        if knee is not None:
            _, row, text, instance_type = knee
            head = front[0][1]
            picks[knee_key] = (
                row,
                "best trade-off of "
                + words
                + " score against "
                + GOAL_NOUNS[goal]
                + " among measured per-hour models"
                + users
                + format(head["score"] - row["score"], ".1f")
                + " points below the most accurate of them ("
                + head["model_name"]
                + ")"
                + pool_gap(row, pool_top)
                + ", "
                + text,
                instance_type,
            )
    return picks


def bedrock_cost_picks(rows, words, top_score, bedrock_prices=None, pool_top=None):
    """{"measured_cost_bedrock" | "knee_cost_bedrock": (row, dimension, None)}: the per-token route's
    own Pareto front of score against the published price per 1K tokens, the input and output rates
    blended at BEDROCK_INPUT_SHARE, over the scored Bedrock rows `bedrock_prices` prices. The measured
    pick is the cheapest within MEASURED_SCORE_TOLERANCE points of `top_score`, the per-token route's
    highest score, the knee as on the per-hour route; `pool_top` as in measured_picks(). The two
    routes' fronts are never compared: per-token and per-hour prices meet only at the user's volume.
    Each value is (None, None, None) when there is no such point."""
    picks = {key: (None, None, None) for key in BEDROCK_COST_PICKS}
    points = []
    for row in rows:
        rates = (bedrock_prices or {}).get(row["model_id"])
        if row["source"] != BEDROCK or row["score"] is None or rates is None:
            continue
        per_input, per_output = rates
        blended = BEDROCK_INPUT_SHARE * per_input + (1 - BEDROCK_INPUT_SHARE) * per_output
        if blended <= 0:
            continue
        text = (
            "about $"
            + format(blended.quantize(Decimal("0.000001")), "f")
            + " per 1K tokens at 3 input to 1 output ($"
            + format(per_input.normalize(), "f")
            + " in / $"
            + format(per_output.normalize(), "f")
            + " out per 1K)"
        )
        points.append((blended, row, text, None))
    front = pareto_front(points)
    within = [
        point
        for point in front
        if top_score is not None and point[1]["score"] >= top_score - MEASURED_SCORE_TOLERANCE
    ]
    if within:
        _, row, text, _ = within[-1]
        picks["measured_cost_bedrock"] = (
            row,
            "lowest published price among per-token models within "
            + str(MEASURED_SCORE_TOLERANCE)
            + " points of the highest per-token "
            + words
            + " score"
            + pool_gap(row, pool_top)
            + ": "
            + text,
            None,
        )
    knee = knee_point(front, floor=knee_floor(top_score))
    if knee is not None:
        _, row, text, _ = knee
        head = front[0][1]
        picks["knee_cost_bedrock"] = (
            row,
            "best trade-off of " + words + " score against published price among "
            "per-token models: "
            + format(head["score"] - row["score"], ".1f")
            + " points below the most accurate of them ("
            + head["model_name"]
            + ")"
            + pool_gap(row, pool_top)
            + ", "
            + text,
            None,
        )
    return picks


def bedrock_latency_picks(rows, words, top_score, latency_rank=None, pool_top=None):
    """{"measured_latency_bedrock": (row, dimension, None)}: the fastest-ranked scored Bedrock row of
    `latency_rank` (load_bedrock_latency_rank) within MEASURED_SCORE_TOLERANCE points of `top_score`,
    the per-token route's highest score, found on the Pareto front of score against rank. The rank
    orders the models without their times, so the front needs no more; the tag names the rank and
    no figure. (None, None, None) when no ranked model is within the tolerance."""
    ranks = latency_rank or {}
    points = [
        (ranks[row["model_id"]], row, "", None)
        for row in rows
        if row["source"] == BEDROCK and row["score"] is not None and row["model_id"] in ranks
    ]
    within = [
        point
        for point in pareto_front(points)
        if top_score is not None and point[1]["score"] >= top_score - MEASURED_SCORE_TOLERANCE
    ]
    if not within:
        return {"measured_latency_bedrock": (None, None, None)}
    rank, row, _, _ = within[-1]
    return {
        "measured_latency_bedrock": (
            row,
            "fastest-ranked time to the first token among per-token models within "
            + str(MEASURED_SCORE_TOLERANCE)
            + " points of the highest per-token "
            + words
            + " score"
            + pool_gap(row, pool_top)
            + ": rank "
            + str(rank)
            + " of the "
            + str(len(ranks))
            + " Bedrock models ranked by time to the first token",
            None,
        )
    }


def _relevance_key(row):
    """Relevance rank first (a model no term reaches after every hit), then newest, then name."""
    return (
        row["relevance"] if row["relevance"] is not None else math.inf,
        _age(row["created"]),
        row["model_name"].lower(),
        row["model_id"],
    )


def _recency_key(row):
    """Newest first, then name: the order of a use case that names no board, which the card match
    does not decide."""
    return (_age(row["created"]), row["model_name"].lower(), row["model_id"])


SMALLEST_BUCKET = "<=10b"


def _family_representative_first(queue, by_relevance=True):
    """A provider's first slot shows a representative model of the family, not its smallest. When
    the leader is in the `<=10b` bucket and a larger sibling has the same relevance standing (the
    terms reach the two cards, or neither), that sibling leads and the small one follows.
    Otherwise the queue is unchanged. The queue is in relevance order, so the siblings the terms
    reach come first, and the walk stops at the first one they do not reach. A model the user's
    words never found cannot lead a family they found. Without `by_relevance` (the recency order)
    the terms play no part: the first larger sibling leads."""
    if len(queue) < 2 or queue[0]["size_bucket"] != SMALLEST_BUCKET:
        return queue
    leader_reached = queue[0]["relevance"] is not None
    for index, row in enumerate(queue[1:], start=1):
        if by_relevance and (row["relevance"] is not None) != leader_reached:
            break
        if row["size_bucket"] not in (SMALLEST_BUCKET, "unknown"):
            return [row] + queue[:index] + queue[index + 1 :]
    return queue


def spread_providers(rows, by_relevance=True):
    """The rows in their order, one provider at a time: the first row of each provider in turn,
    then the second of each, so a cut of six is six families rather than six sizes of one. Each
    provider's first row is a representative of the family (see _family_representative_first)."""
    queues: Dict[str, Any] = {}
    order = []
    for row in rows:
        if row["provider"] not in queues:
            queues[row["provider"]] = []
            order.append(row["provider"])
        queues[row["provider"]].append(row)
    for provider in order:
        queues[provider] = _family_representative_first(queues[provider], by_relevance)
    spread = []
    while any(queues.values()):
        for provider in order:
            if queues[provider]:
                spread.append(queues[provider].pop(0))
    return spread


def interleave(by_source):
    """One row from each source in turn, in SOURCES order, until every list is spent."""
    lists = [by_source[source] for source in SOURCES if by_source.get(source)]
    merged = []
    for position in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if position < len(rows):
                merged.append(rows[position])
    return merged


def task_tier(row, task):
    """The part of TASK_TIERS a row falls in for `task`, a row of references/task-providers.md as
    the decision carries it: `listed` for a model for the task from a provider the row lists, `task`
    for the task's other models, `rest` for the rest of the pool."""
    if not set(row.get("tasks") or ()) & set(task["tasks"]):
        return "rest"
    return (
        "listed" if row["provider"] in {family_key(name) for name in task["providers"]} else "task"
    )


def relevance_order(rows, source=None, recency=False, task=None):
    """The relevance order: per source, sorted by _relevance_key and spread across providers;
    the sources interleaved, or one source alone. With `recency`, the recency order: sorted by
    _recency_key, and the terms play no part in the spread either. With `task`, the recency order
    of each part of TASK_TIERS in turn."""
    if task is not None:
        return [
            row
            for tier in TASK_TIERS
            for row in relevance_order(
                [row for row in rows if task_tier(row, task) == tier], source, recency=True
            )
        ]
    key = _recency_key if recency else _relevance_key
    by_source = {
        name: spread_providers(
            sorted((row for row in rows if row["source"] == name), key=key),
            by_relevance=not recency,
        )
        for name in SOURCES
    }
    return by_source[source] if source else interleave(by_source)


def rank(catalog, terms, relevance, decision, source=None, inherited=None):
    """The ordered rows: the scored block by score when the gate passed, then the rest in the
    relevance order, or the recency order when the use case names no board (`no_board`), by task
    first when the decision carries a `task` row of references/task-providers.md, each row then
    carrying its `task_tier`. `relevance` maps model ids of both sources to their rank; `decision`
    is the output of coverage(); `inherited` is inherited_scores() of the version removal."""
    validate_catalog(catalog)
    records = [r for r in catalog["candidates"] if source is None or r["source"] == source]
    rows = rows_for(records, relevance, decision["scores"], inherited)
    task = decision.get("task")
    scored = sorted(
        (row for row in rows if row["score"] is not None),
        key=lambda row: (-row["score"], row["model_name"].lower(), row["model_id"]),
    )
    ordered = scored + relevance_order(
        [row for row in rows if row["score"] is None],
        source,
        recency=bool(decision.get("no_board")),
        task=task,
    )
    for position, row in enumerate(ordered, start=1):
        row["rank"] = position
        if task is not None:
            row["task_tier"] = task_tier(row, task)
    return ordered


# ---- superseded versions and the cut ---------------------------------------------------------


def _name_tokens(name, letter_versions=True):
    glued = LETTER_VERSION if letter_versions else GLUED_VERSION
    tokens = []
    for token in re.sub(r"[-_/()]+", " ", (name or "").lower()).split():
        # A precision or size label stays whole: NVFP4 is a build, not the word nvfp and version 4.
        tokens += (
            [token]
            if token in VARIANT_WORDS or SIZE_TOKEN.match(token)
            else glued.sub(r"\1 \2", token).split()
        )
    return tokens


def generates_text(record):
    """Whether a catalog record is a model that generates text: every Bedrock record, and a hub record
    whose tasks include text generation."""
    if record.get("source") == BEDROCK:
        return True
    return bool(TEXT_GENERATION_TASKS.intersection((record.get("card") or {}).get("tasks") or []))


def _release_date(token):
    """The release date a four-digit token states (MMDD as in 0731, or YYMM as in 2507), else None."""
    if not re.fullmatch(r"\d{4}", token):
        return None
    first, second = int(token[:2]), int(token[2:])
    if (1 <= first <= 12 and 1 <= second <= 31) or (20 <= first <= 35 and 1 <= second <= 12):
        return int(token)
    return None


def name_parts(name, provider=None, letter_versions=True):
    """(family, version, date) of a model name. The family is the name without its version, size,
    variant words, release date, and provider. The version is a tuple with trailing zeros dropped,
    or None when the name states none: a v-version when the name has one, else the first version
    glued to a word (Qwen3.8; Kimi K3.1 with `letter_versions`), dotted (Claude Haiku 4.5), or a
    plain number under 10 (Gemma 2). The date is a release date the name states after or instead of
    its version (the 0731 of DeepSeek-V4-Flash-0731), or None."""
    tokens = _name_tokens(name, letter_versions)
    marked = next((token for token in tokens if V_VERSION.match(token)), None)
    family, version, date = [], None, None
    for token in tokens:
        if SIZE_TOKEN.match(token) or token in VARIANT_WORDS:
            continue
        if date is None and _release_date(token) is not None:
            date = _release_date(token)
            continue
        match = VERSION_TOKEN.match(token)
        if match and version is None:
            # Without a v-version, a token here has no v: dotted, or a whole number.
            counts = token == marked if marked else "." in token or int(token) < PLAIN_VERSION_BELOW
            if counts:
                version = tuple(int(part) for part in match.group(1).split("."))
                continue
        family.append(token)
    while version and len(version) > 1 and version[-1] == 0:
        version = version[:-1]
    provider_words = set(re.sub(r"[^a-z0-9]+", " ", (provider or "").lower()).split()) | {
        family_key(provider)
    }
    without_provider = [token for token in family if token not in provider_words]
    return " ".join(without_provider or family), version, date


def family_version(name, provider=None, letter_versions=True):
    """(family, version) of a model name, the version as one tuple that orders releases of a family:
    a release date refines its version (DeepSeek-V4-Flash < DeepSeek-V4-Flash-0731 < DeepSeek-V4.1-Flash)
    and stands for it when the name states none (Mistral Large 2407)."""
    family, version, date = name_parts(name, provider, letter_versions)
    if date is None:
        return family, version
    return family, (date,) if version is None else version + (0, date)


def parameters(name):
    """Total parameters in billions that a model name states (8x7B is 56), or None."""
    for token in _name_tokens(name):
        match = PARAMETERS_TOKEN.match(token)
        if match:
            experts, count, unit = match.groups()
            total = float(count) * int(experts or 1)
            return total / 1000 if unit == "m" else total
    return None


def active_parameters(name):
    """Active parameters in billions that a mixture-of-experts name states (Qwen3.6-35B-A3B is 3),
    or None for a dense model."""
    for token in _name_tokens(name):
        match = ACTIVE_TOKEN.match(token)
        if match:
            return float(match.group(1))
    return None


def _within_ratio(one, other):
    return max(one, other) <= SAME_SIZE_RATIO * min(one, other)


def _same_size(one, other):
    """Both names state a size and the two are within SAME_SIZE_RATIO, or neither states one and
    the catalog gives both the same size bucket (Nova Lite and Nova 2 Lite). A mixture of experts
    and a dense model are never one size (Qwen3.6-35B-A3B is not a version of Qwen3.8-27B), and two
    mixtures also match on their active counts."""
    if (one["active"] is None) != (other["active"] is None):
        return False
    if one["active"] is not None and not _within_ratio(one["active"], other["active"]):
        return False
    if one["parameters"] is not None and other["parameters"] is not None:
        return _within_ratio(one["parameters"], other["parameters"])
    # A record the catalog has no size for matches any bucket: nothing tells the two apart (the hub has
    # a size for DeepSeek-V4.1-Flash and none for DeepSeek-V4-Flash).
    return (
        one["parameters"] is None
        and other["parameters"] is None
        and (one["bucket"] == other["bucket"] or "unknown" in (one["bucket"], other["bucket"]))
    )


def _is_newer(version, other):
    """A stated version is newer than no version and than a lower one of its kind; a release date
    and a generation number never compare, and no version is never newer."""
    if version is None:
        return False
    if other is None:
        return True
    if (version[0] >= DATE_VERSION_FROM) != (other[0] >= DATE_VERSION_FROM):
        return False
    return version > other


def _replaces(other, entry):
    """Whether `other` is a newer version of `entry`. On one route the full version counts, its
    release date included. Across routes both must state a version and the other's must be newer
    without the date: the two routes name one release differently (Ministral 14B 3.0 on Bedrock is
    Ministral 3 14B 2512 on the hub), and an unversioned name says nothing about its release."""
    if other["record"]["source"] == entry["record"]["source"]:
        return _is_newer(other["version"], entry["version"])
    return (
        entry["release"] is not None
        and other["release"] is not None
        and _is_newer(other["release"], entry["release"])
    )


def _other_major_on_the_hub(other, entry):
    """Whether `other` is a hub record of another major version than `entry`, a Bedrock record: a
    different model beside it, not a newer version of it (Gemma 4 on the hub, Gemma 3 on Bedrock).
    """
    return (
        entry["record"]["source"] == BEDROCK
        and other["record"]["source"] == JUMPSTART
        and entry["release"] is not None
        and other["release"] is not None
        and other["release"][0] != entry["release"][0]
    )


def _held_back(entry, family, pinned):
    """The Bedrock version that stays in place of `entry`, a hub record of a newer minor version that
    Bedrock does not serve, or None. MiniMax-M2.7 is on the hub alone, on p5en, and MiniMax M2.5 on
    Bedrock runs on no instance of the user's, so M2.5 stays and M2.7 is left off. Bedrock serving
    this release or a newer one, a pinned model, and another major version (_other_major_on_the_hub)
    hold nothing back."""
    if (
        entry["record"]["source"] != JUMPSTART
        or entry["release"] is None
        or entry["record"]["model_id"] in pinned
    ):
        return None
    on_bedrock = [
        other
        for other in family
        if other["record"]["source"] == BEDROCK
        and other["release"] is not None
        and _same_size(entry, other)
    ]
    if any(not _is_newer(entry["release"], other["release"]) for other in on_bedrock):
        return None
    kept = [
        other
        for other in on_bedrock
        if other["release"][0] == entry["release"][0] and (entry["tuned"] or not other["tuned"])
    ]
    if not kept:
        return None
    return max(
        kept,
        key=lambda other: (
            other["release"],
            other["tuned"] == entry["tuned"],
            -len(other["name"]),
            other["name"],
        ),
    )


def supersede(records, scores=None, pinned=frozenset()):
    """Return the remaining records and version removals.

    A newer version replaces a model of the same provider, family, and size, on either route, so the
    newest version stays even when the older one is the only one on its route (Kimi K3 on the hub
    gives way to Kimi K3.1 on Bedrock). Two cases go the other way. A newer minor version that only
    the hub serves is left off for the newest version of its major on Bedrock (_held_back), whatever
    the two score: MiniMax M2.5 on Bedrock stays and MiniMax-M2.7 is left off, marked
    `kept_on_bedrock` with its `default_instance`. And another major version on the hub replaces
    nothing on Bedrock (_other_major_on_the_hub): Gemma 3 on Bedrock stays beside Gemma 4 on the hub.
    With scores, its score must be equal or higher, or the two scores must be absent.
    None selects newest-only behavior when no board orders the cut.

    A model in `pinned` (the hub ids references/prioritized-models.md pins) is never removed, and
    every other version of its family and size, older or newer, gives way to it under the same
    instruct rule: the pin names one exact model, because a newer version is not known to work yet.
    """
    keyed = []
    families: Dict[str, Any] = {}
    for record in records:
        name = record.get("model_name") or record["model_id"]
        letters = generates_text(record)
        family, release, _ = name_parts(name, record.get("provider"), letters)
        _, version = family_version(name, record.get("provider"), letters)
        tokens = _name_tokens(name, letters)
        entry = {
            "record": record,
            "family": (family_key(record.get("provider")), family),
            "version": version,
            "release": release,
            "name": name,
            "parameters": parameters(name),
            "active": active_parameters(name),
            "bucket": record.get("size_bucket") or "unknown",
            "score": scores.get(record["model_id"]) if scores is not None else None,
            "marked_tuned": bool(TUNED_WORDS.intersection(tokens)),
            "marked_base": "base" in tokens,
            "marked_v": any(V_VERSION.match(token) for token in tokens),
        }
        keyed.append(entry)
        families.setdefault(entry["family"], []).append(entry)
    # A name with no tuning word is a tuned model unless it says Base, or a model of its version, release
    # date included, does say Instruct, IT, or Chat (Meta Llama 3.1 8B beside Llama-3.1-8B-Instruct), or it
    # marks its version with v in a family that names its tuned models Instruct-v (Mixtral-8x22B V1 beside
    # Mixtral-8x22B-Instruct-v0.1): then it is a base model. Newer releases drop the word: Qwen3.8 27B is tuned,
    # and so is Qwen3-32B, whose release names no model Instruct (Qwen3-30B-A3B-Instruct-2507 is a later one).
    tuned_versions = {
        (entry["family"], entry["version"]) for entry in keyed if entry["marked_tuned"]
    }
    v_tuned_families = {
        entry["family"] for entry in keyed if entry["marked_tuned"] and entry["marked_v"]
    }
    for entry in keyed:
        entry["tuned"] = entry["marked_tuned"] or (
            not entry["marked_base"]
            and (entry["family"], entry["version"]) not in tuned_versions
            and not (entry["marked_v"] and entry["family"] in v_tuned_families)
        )
    held_back = {
        id(entry): kept
        for entry in keyed
        for kept in [_held_back(entry, families[entry["family"]], pinned)]
        if kept is not None
    }
    eligible, superseded = [], []
    for entry in keyed:
        if entry["record"]["model_id"] in pinned:
            eligible.append(entry["record"])
            continue
        # The rules of a newer version below, but in either direction and on either route: a tuned model
        # gives way only to a pinned tuned model, of the same size.
        holder = next(
            (
                other
                for other in families[entry["family"]]
                if other is not entry
                and other["record"]["model_id"] in pinned
                and _same_size(entry, other)
                and (other["tuned"] or not entry["tuned"])
            ),
            None,
        )
        if holder is not None:
            removal = {
                "model_id": entry["record"]["model_id"],
                "model_name": entry["record"].get("model_name") or entry["record"]["model_id"],
                "source": entry["record"]["source"],
                "superseded_by": holder["record"].get("model_name") or holder["record"]["model_id"],
                "held_for_pin": True,  # left off for a pinned model, newer or older: not "an older version"
            }
            if holder["record"]["source"] != entry["record"]["source"]:
                removal["superseded_by_source"] = holder["record"]["source"]
            superseded.append(removal)
            continue
        if id(entry) in held_back:
            kept = held_back[id(entry)]["record"]
            facts = (entry["record"].get("card") or {}).get("hub_document") or {}
            superseded.append(
                {
                    "model_id": entry["record"]["model_id"],
                    "model_name": entry["record"].get("model_name") or entry["record"]["model_id"],
                    "source": entry["record"]["source"],
                    "superseded_by": kept.get("model_name") or kept["model_id"],
                    "superseded_by_source": kept["source"],
                    "kept_on_bedrock": True,  # a newer version, left off: not "an older version"
                    "default_instance": facts.get("default_inference_instance_type"),
                }
            )
            continue
        # A tuned model gives way only to a newer tuned model: a base model is another choice, not a
        # newer version of it (Meta Llama 3 8B Instruct stays when the only newer 8B is the 3.1 base).
        # A base model may still give way to a newer tuned one (a Neuron or unversioned base).
        newer = [
            other
            for other in families[entry["family"]]
            if other is not entry
            and _same_size(entry, other)
            and _replaces(other, entry)
            and id(other) not in held_back
            and not _other_major_on_the_hub(other, entry)
            and (other["tuned"] or not entry["tuned"])
            and (
                scores is None
                or (entry["score"] is None and other["score"] is None)
                or (
                    entry["score"] is not None
                    and other["score"] is not None
                    and other["score"] >= entry["score"]
                )
            )
        ]
        if not newer:
            eligible.append(entry["record"])
            continue
        # The newest; a generation number before a release date, since the two do not compare (an unversioned
        # Mistral Large gives way to Mistral Large 3, not to Mistral Large 24.11); of equal versions, an instruct
        # model for an instruct model, then the plainest name (Llama 3 8B Instruct gives way to Llama 3.1 8B
        # Instruct, not to the 3.1 base or its Neuron build).
        best = max(
            newer,
            key=lambda other: (
                other["version"][0] < DATE_VERSION_FROM,
                other["version"],
                other["tuned"] == entry["tuned"],
                -len(other["name"]),
                other["name"],
            ),
        )["record"]
        removal = {
            "model_id": entry["record"]["model_id"],
            "model_name": entry["record"].get("model_name") or entry["record"]["model_id"],
            "source": entry["record"]["source"],
            "superseded_by": best.get("model_name") or best["model_id"],
        }
        if best["source"] != entry["record"]["source"]:
            removal["superseded_by_source"] = best[
                "source"
            ]  # the replacement is on the other route
        superseded.append(removal)
    return eligible, superseded


def chain_replacements(entries):
    """The removals with each replacement a model that stayed: an entry whose replacement was itself
    removed (Gemma 7B left for Gemma 2 9B, which left for a 12B the 7B is not one size with) is
    re-pointed to the model that replaced its replacement, on whichever route it is. inherited_scores reads
    this list, so a scored version's standing reaches the model that stayed; the output keeps each
    removal's direct replacement."""
    replaced_by = {
        (entry["source"], entry["model_name"]): (
            entry.get("superseded_by_source", entry["source"]),
            entry["superseded_by"],
        )
        for entry in entries
    }
    resolved = []
    for entry in entries:
        place, hops = (
            entry.get("superseded_by_source", entry["source"]),
            entry["superseded_by"],
        ), 0
        while place in replaced_by and hops < len(entries):
            place, hops = replaced_by[place], hops + 1
        resolved.append(_with_replacement(entry, place))
    return resolved


def _with_replacement(entry, place):
    """The removal entry pointing at `place`, (route, name) of its replacement; the route is named
    only when it is not the entry's own."""
    source, name = place
    out = {key: value for key, value in entry.items() if key != "superseded_by_source"}
    out["superseded_by"] = name
    if source != entry["source"]:
        out["superseded_by_source"] = source
    return out


def inherited_scores(superseded, records, scores):
    """{model id: (score, predecessor name)} for each remaining record that replaced a scored version
    and has no score of its own on the ordering board: the newest version takes its predecessor's
    place in the order (Qwen3.8 27B stands where Qwen3.6-27B stood at 86.2%), so a line the board has
    not caught up with is still recommended. Of several scored predecessors, the highest counts."""
    by_name = {
        (record["source"], record.get("model_name") or record["model_id"]): record["model_id"]
        for record in records
    }
    inherited: Dict[str, Any] = {}
    for entry in superseded:
        if entry.get("kept_on_bedrock"):
            # The model that stayed is the older version: the newer one's score is not its own.
            continue
        score = scores.get(entry["model_id"])
        replacement = by_name.get(
            (entry.get("superseded_by_source", entry["source"]), entry["superseded_by"])
        )
        if score is None or replacement is None or replacement in scores:
            continue
        if replacement not in inherited or score > inherited[replacement][0]:
            inherited[replacement] = (score, entry["model_name"])
    return inherited


# The smallest size a catalog bucket can hold, in billions; a bucket with no floor has none.
BUCKET_FLOOR = {"11b-70b": 11, "71b-100b": 71, ">100b": 101}


def stated_size(record):
    """(billions, text) of the smallest size the record is known to have: the parameters its name
    states, else the floor of its catalog bucket; (None, None) when neither says."""
    stated = parameters(record.get("model_name") or record["model_id"])
    if stated is not None:
        return stated, (str(int(stated)) if stated == int(stated) else str(stated)) + "B"
    floor = BUCKET_FLOOR.get(record.get("size_bucket") or "")
    if floor is not None:
        return floor, "bucket " + record["size_bucket"]
    return None, None


def apply_size_ceiling(records, max_parameters):
    """(kept, removed). A per-hour (JumpStart) model known to be larger than the ceiling leaves the
    pool; a per-token (Bedrock) model stays, because it runs on no instance of the user's, and so
    does a model whose size nothing states. `removed` names each with the size that put it over."""
    if max_parameters is None:
        return records, []
    if max_parameters <= 0:
        raise ValueError("--max-parameters must be more than 0")
    kept, removed = [], []
    for record in records:
        size, text = stated_size(record)
        if record["source"] == JUMPSTART and size is not None and size > max_parameters:
            removed.append(
                {
                    "model_id": record["model_id"],
                    "model_name": record.get("model_name") or record["model_id"],
                    "source": record["source"],
                    "size": text,
                }
            )
        else:
            kept.append(record)
    return kept, removed


def apply_hosting_filter(records, catalog, identities=None, pinned=frozenset()):
    """(kept, removed). A hub record whose document says the base model is not hostable, and whose
    model has no Bedrock record in `records` (the two routes grouped as the table helper groups them),
    has no hosting option for the base model: nothing can evaluate or deploy it, so it leaves the pool.
    The same record with a Bedrock twin in the pool stays, as that per-token row (Nova 2.0 Lite). Under
    --source jumpstart the twin is not in the pool, so the record leaves: the table helper refuses a
    model with no hosting option on the route --source names. A record whose
    document was not read keeps its place: `hostable` is then unknown, not false, and so does a pinned
    model, since the pins are the team's own list and supersede() never removes one either. The user
    can still name such a model to build_shortlist_table.py, whose `Fine-tune first` table shows it.
    """
    served: Set[Any] = set()
    for group in model_groups({**catalog, "candidates": records}, identities):
        if any(record["source"] == BEDROCK for record in group):
            served.update((record["source"], record["model_id"]) for record in group)
    kept, removed = [], []
    for record in records:
        unhostable = ((record.get("card") or {}).get("hub_document") or {}).get("hostable") is False
        if (
            record["source"] == JUMPSTART
            and unhostable
            and record["model_id"] not in pinned
            and (record["source"], record["model_id"]) not in served
        ):
            removed.append(
                {
                    "model_id": record["model_id"],
                    "model_name": record.get("model_name") or record["model_id"],
                    "source": record["source"],
                }
            )
        else:
            kept.append(record)
    return kept, removed


# True on both removals apply_hosting_filter makes: no Bedrock record at all, or one --source jumpstart left out.
NO_HOSTING_OPTION_TEXT = "Left off with no hosting option for the base model (customization-only, and no Bedrock record among this run's sources): "


def size_ceiling_record(max_parameters, removed):
    """What the cut file and the output carry about the ceiling, or None when the user set none."""
    if max_parameters is None:
        return None
    figure = (
        str(int(max_parameters)) if max_parameters == int(max_parameters) else str(max_parameters)
    )
    return {
        "max_parameters": max_parameters,
        "applies_to": JUMPSTART,
        "removed": removed,
        "assumption": "Size ceiling "
        + figure
        + "B applied to the per-hour models ("
        + str(len(removed))
        + " left off); per-token models run on no instance of yours, so it does not apply to them.",
    }


def group_index(catalog, identities=None):
    """{(source, model id): group}: a model on both routes is one group, as the table helper groups it."""
    return {
        (record["source"], record["model_id"]): index
        for index, records in enumerate(model_groups(catalog, identities))
        for record in records
    }


def _board_words(board):
    return BOARD_WORDS.get(board, (board or "").replace("_", " "))


# The rank word of a standing in a pick's tag. _standing_below() reads the word that compose_cut(),
# fine_tunable_pick(), and add_route_dimensions() write, so the writers and the reader share it.
HIGHEST = "highest "
NEXT_HIGHEST = "next-highest "
# The scope of each "highest <words> score<scope>" standing of a pick's tag: the whole pool, the
# per-token (Bedrock) rows, and the per-hour rows at 10B parameters or fewer. TUNE_SUFFIX is the
# fine-tunable scope, and list_scope() the scope of a pick's other row.
POOL_SCOPE = " in the pool"
PER_TOKEN_SCOPE = " among per-token options"
SMALL_SCOPE = " at 10B parameters or fewer"


SMALL_PARAMETERS = 10


def _small(row):
    """At 10B parameters or fewer: the catalog's size bucket, or the size the name states when the
    catalog has none (Qwen3.5-9b)."""
    if row["size_bucket"] != "unknown":
        return row["size_bucket"] == SMALLEST_BUCKET
    stated = parameters(row["model_name"])
    return stated is not None and stated <= SMALL_PARAMETERS


def inherited_dimension(predecessor, dimension):
    """The tag of a pick that holds its scored predecessor's standing: "newest version of Qwen3.6-27B,
    which holds the highest general-knowledge score among models SageMaker can fine-tune"."""
    return "newest version of " + predecessor + ", which holds the " + dimension


def compose_cut(
    rows,
    decision,
    groups,
    size,
    priority="accuracy",
    relevance_picks=MAX_RELEVANCE_PICKS,
    hostable=None,
    boards=(),
    fine_tunable_covered=0,
    keep_fine_tunable=True,
    fine_tune_ruled_out=False,
    return_first_count=False,
    measured=None,
    prices=None,
    bedrock_prices=None,
    bedrock_latency_rank=None,
):
    """The shortlist: up to `size` of the ordered rows, one per model group, each with the dimension
    it wins. With a board: the dimension picks in the priority's order, up to `relevance_picks`
    models the terms reach, then the next scores and the unscored rows, a new provider first. With no
    board: the relevance order, a new provider first, or the recency order when the use case names
    no board (`no_board`), each part of TASK_TIERS in turn when the decision carries a `task`.
    `hostable` is hostable_index(catalog), read
    for the per-hour standing of a pick on both routes.

    The cut keeps FINE_TUNABLE_ROWS models SageMaker can fine-tune when the rows hold them, the
    `fine_tunable_covered` prioritized rows that are one counting toward them, unless not
    `keep_fine_tunable` (the user ruled fine-tuning out): while fewer are in the cut, the last pick
    SageMaker cannot fine-tune gives its place to fine_tunable_pick() over `boards`, the use case's
    boards in their order. With `fine_tune_ruled_out` (--no-fine-tune) the cut also takes no
    "highest score among models SageMaker can fine-tune" pick: no model joins it only for being
    fine-tunable, while one picked on its own merits stays. When the prioritized rows already hold
    FINE_TUNABLE_ROWS of them (the two pins), they stand in that pick's place, so the cut skips it.
    With `return_first_count`, the result is (picks, how many of them are the dimension picks)."""
    picks: List[Any] = []
    taken, providers = set(), set()
    first_count = 0

    def take(row, dimension, instance_type=None, measured_pick=False):
        group = groups.get((row["source"], row["model_id"]), (row["source"], row["model_id"]))
        if row.get("score_from") and measured_pick:
            # A measured pick's tag is the row's own measurement or price, but the score it is measured
            # against is its predecessor's: the tag says so.
            dimension = dimension + "; its score is its predecessor " + row["score_from"] + "'s"
        if group in taken:
            if measured_pick:
                attach_measurement(group, row["source"], dimension, instance_type)
            return False
        if len(picks) >= size:
            return False
        taken.add(group)
        providers.add(row["provider"])
        if row.get("score_from") and not measured_pick:
            # The row stands where its scored predecessor stood: the tag says whose standing it holds.
            dimension = inherited_dimension(row["score_from"], dimension)
        pick = {
            "model_id": row["model_id"],
            "model_name": row["model_name"],
            "source": row["source"],
            "dimension": dimension,
        }
        if instance_type is not None:
            pick["instance_type"] = instance_type
        picks.append(pick)
        return True

    def attach_measurement(group, route, dimension, instance_type):
        """A measured or priced pick whose model the cut already lists on its other route's row (a model
        on both routes) keeps its basis: the listed pick's row on `route` takes the pick's tag, and a
        per-hour pick's instance type joins it. A row that already has a measured basis keeps it."""
        pick = next(
            (
                pick
                for pick in picks
                if groups.get(
                    (pick["source"], pick["model_id"]), (pick["source"], pick["model_id"])
                )
                == group
            ),
            None,
        )
        if pick is None or pick["source"] == route or route in (pick.get("route_dimensions") or {}):
            return
        if instance_type is not None:
            if "instance_type" in pick:
                return
            pick["instance_type"] = instance_type
        pick["route_dimensions"] = {pick["source"]: pick["dimension"], route: dimension}

    scored = [row for row in rows if row["score"] is not None]
    unscored = [row for row in rows if row["score"] is None]
    if scored:
        words = _board_words(decision["board"])
        firsts = {
            "accuracy": (scored[0], HIGHEST + words + " score" + POOL_SCOPE, None),
            "top_score_bedrock": (
                next((row for row in scored if row["source"] == BEDROCK), None),
                HIGHEST + words + " score" + PER_TOKEN_SCOPE,
                None,
            ),
            # Small stands in for a cheap or fast instance, so only a per-hour row is the size pick.
            "size_sagemaker": (
                next((row for row in scored if row["source"] == JUMPSTART and _small(row)), None),
                HIGHEST + words + " score" + SMALL_SCOPE,
                None,
            ),
            "tune_sagemaker": (
                next((row for row in scored if row.get("fine_tunable") is True), None),
                HIGHEST + words + " score" + TUNE_SUFFIX,
                None,
            ),
            **measured_picks(
                measured_candidates(rows, measured or {}),
                measured or {},
                words,
                (route_top(rows, JUMPSTART, hostable) or {}).get("score"),
                prices,
                pool_top=scored[0],
            ),
            **bedrock_cost_picks(
                rows,
                words,
                (route_top(rows, BEDROCK) or {}).get("score"),
                bedrock_prices,
                pool_top=scored[0],
            ),
            **bedrock_latency_picks(
                rows,
                words,
                (route_top(rows, BEDROCK) or {}).get("score"),
                bedrock_latency_rank,
                pool_top=scored[0],
            ),
        }
        order = PRIORITY_ORDER[priority]
        # The Bedrock cost and latency picks replace the per-token pick when they found a priced or
        # ranked Bedrock model, and
        # the per-hour measured picks replace the size pick (small as a stand-in for cheap or fast)
        # when they found a measured model.
        # With no model within the tolerance, a route's trade-off pick takes its measured pick's place, so
        # the route's first pick for the goal still comes in its turn.
        for key in order:
            knee_key = "knee_" + key[len("measured_") :]
            if key.startswith("measured_") and firsts[key][0] is None and knee_key in order:
                firsts[key], firsts[knee_key] = firsts[knee_key], (None, None, None)
        priced_bedrock = any(firsts[key][0] is not None for key in order if key in BEDROCK_PICKS)
        measured_per_hour = any(
            firsts[key][0] is not None
            for key in order
            if key.startswith(("measured_", "knee_")) and key not in BEDROCK_PICKS
        )
        for key in order:
            if key == "tune_sagemaker" and (
                fine_tune_ruled_out or fine_tunable_covered >= FINE_TUNABLE_ROWS
            ):
                continue
            row, dimension, instance_type = firsts[key]
            if (
                row is None
                or (key == "top_score_bedrock" and priced_bedrock and priority != "accuracy")
                or (key == "size_sagemaker" and measured_per_hour)
            ):
                continue
            take(
                row, dimension, instance_type, measured_pick=key.startswith(("measured_", "knee_"))
            )
        first_count = len(picks)
        # Hub Search ranks and Bedrock BM25 ranks are separate lists, never compared: each source
        # keeps its own order and the two are interleaved, as in the relevance order.
        hits = relevance_order([row for row in rows if row["relevance"] is not None])
        added = 0
        for row in hits:
            if added >= relevance_picks:
                break
            if take(row, "its card or description mentions the user's terms"):
                added += 1
        fills: Tuple[Tuple[List[Any], str, str], ...] = (
            (
                scored,
                NEXT_HIGHEST + words + " score, another provider",
                NEXT_HIGHEST + words + " score",
            ),
            (
                unscored,
                "no " + words + " score yet; next in the relevance order, another provider",
                "no " + words + " score yet; next in the relevance order",
            ),
        )
    elif decision.get("no_board") and decision.get("task"):
        # The task's listed providers, then its other models, then the rest: each part fills the cut
        # before the next, a new provider first within it.
        fills = tuple(
            ([row for row in unscored if row.get("task_tier") == tier], *TASK_FILL_TAGS[tier])
            for tier in TASK_TIERS
        )
    elif decision.get("no_board"):
        # No benchmark measures the use case, and the card match does not order it: the recency order.
        fills = ((unscored, *TASK_FILL_TAGS["rest"]),)
    else:
        fills = ((unscored, "in the relevance order, a new provider", "in the relevance order"),)
    for pool, new_provider, any_provider in fills:
        for fresh in (True, False):
            for row in pool:
                if len(picks) >= size:
                    break
                if fresh and row["provider"] in providers:
                    continue
                take(row, new_provider if fresh else any_provider)
    while keep_fine_tunable and size >= 1:
        have = fine_tunable_covered + sum(_group_fine_tunable(pick, rows, groups) for pick in picks)
        if have >= FINE_TUNABLE_ROWS:
            break
        row, dimension = fine_tunable_pick(
            [row for row in rows if _group_of(row, groups) not in taken],
            boards,
            next_one=have > 0,
            newest=bool(decision.get("no_board")),
        )
        if row is None:
            break
        if len(picks) >= size:
            # The last pick SageMaker cannot fine-tune gives its place; with none, the cut is full of them.
            index = next(
                (
                    i
                    for i in range(len(picks) - 1, -1, -1)
                    if not _group_fine_tunable(picks[i], rows, groups)
                ),
                None,
            )
            if index is None:
                break
            taken.discard(_group_of(picks.pop(index), groups))
            if index < first_count:
                first_count -= (
                    1  # a dimension pick gave its place: the pins still follow the ones left
                )
        take(row, dimension)
    add_route_dimensions(
        picks, rows, groups, _board_words(decision["board"]) if scored else None, hostable or {}
    )
    return (picks, first_count) if return_first_count else picks


TUNE_SUFFIX = " among models SageMaker can fine-tune"
# The fine-tunable pick's words for its part of TASK_TIERS, when the cut orders by task.
TASK_TUNE_WORDS = {
    "listed": " for the task, from a provider this skill lists for it,",
    "task": " for the task",
}
# Models SageMaker can fine-tune that every cut keeps, prioritized rows included, when the pool holds
# them: two starting points, so a user whose base models fall short can compare fine-tuning both.
FINE_TUNABLE_ROWS = 2


def _group_of(row, groups):
    return groups.get((row["source"], row["model_id"]), (row["source"], row["model_id"]))


def _group_fine_tunable(pick, rows, groups):
    """Whether the pick's model group has a hub record SageMaker can fine-tune."""
    group = _group_of(pick, groups)
    return any(
        row["source"] == JUMPSTART
        and row.get("fine_tunable") is True
        and _group_of(row, groups) == group
        for row in rows
    )


def with_fine_tunable(cut, rows, groups):
    """The cut with each pick's `fine_tunable`: whether SageMaker can fine-tune the model, its record on
    the other route counting, as the two-model rule counts it. The cut file and the printed cut carry
    it, so a check of the rule reads the rule's own answer (a Bedrock pick whose hub twin SageMaker
    can fine-tune counts)."""
    return [{**pick, "fine_tunable": _group_fine_tunable(pick, rows, groups)} for pick in cut]


def fine_tunable_pick(rows, boards, next_one=False, newest=False):
    """(row, dimension) of the model SageMaker can fine-tune that a cut short of them keeps, or
    (None, None) when the rows hold none: the highest score on the first of `boards` that scores one
    (the use case's boards in their order, MMLU-Pro last), else the first in the relevance order, or
    the newest with `newest` (a use case that names no board), by the rows' `task_tier` first when
    the cut orders by task, the tag then saying which part the model is from.
    `next_one` words the tag for a cut that already holds one ("next-highest ...")."""
    rank_word = NEXT_HIGHEST if next_one else HIGHEST
    tunable = [
        row for row in rows if row["source"] == JUMPSTART and row.get("fine_tunable") is True
    ]
    if not tunable:
        return None, None
    for board in boards:
        scored = [row for row in tunable if row["model_id"] in board.scores]
        if scored:
            best = sorted(
                scored, key=lambda row: (-board.scores[row["model_id"]], _relevance_key(row))
            )[0]
            return best, rank_word + _board_words(board.key) + " score" + TUNE_SUFFIX
    if newest:
        # When the cut orders by task, the task's models come before the rest of the pool.
        def by_task_then_date(row):
            return (
                TASK_TIERS.index(row["task_tier"]) if row.get("task_tier") in TASK_TIERS else 0,
                _recency_key(row),
            )

        best = sorted(tunable, key=by_task_then_date)[0]
        return (
            best,
            ("next-newest" if next_one else "newest")
            + TASK_TUNE_WORDS.get(best.get("task_tier"), "")
            + TUNE_SUFFIX,
        )
    best = sorted(tunable, key=_relevance_key)[0]
    if best["relevance"] is not None:
        return (
            best,
            ("next-closest" if next_one else "closest")
            + " match to the user's terms"
            + TUNE_SUFFIX,
        )
    return best, ("next" if next_one else "first") + " in the relevance order" + TUNE_SUFFIX


# The dimension tags that hold on one route only: the cut's per-token pick and its fine-tunable
# pick. A model with both routes has a row in each table, and the other table's row needs a basis
# that is true there.
ROUTE_BOUND = {
    "among per-token options": BEDROCK,
    "among models SageMaker can fine-tune": JUMPSTART,
    # The measured and trade-off picks rank one route's rows: the per-hour ones on the Hub's
    # hosting benchmarks, the per-token ones on their published prices.
    "per-hour models": JUMPSTART,
    "per-token models": BEDROCK,
}
ROUTE_LABELS = {BEDROCK: "per-token", JUMPSTART: "per-hour"}


def list_scope(route):
    """The scope of a pick's standing in the other table of its model: the cut's rows of `route`."""
    return " among the " + ROUTE_LABELS[route] + " rows in this list"


def _route_rows(row, hostable):
    """The routes whose tables show this record: a Bedrock record pays per token; a hub record pays
    per hour unless its document says it is not hostable (a customization-only record)."""
    if row["source"] == BEDROCK:
        return {BEDROCK}
    return set() if hostable.get((row["source"], row["model_id"])) is False else {JUMPSTART}


def add_route_dimensions(picks, rows, groups, words, hostable):
    """Give each pick whose dimension holds on one route a `route_dimensions` entry: that dimension
    for its own route, and for the model's other route its standing among the cut's rows of that
    table (the rows in this list, not the whole pool), so the agent has a sourced basis for each
    row's reason of a model on both routes. A pick whose
    dimension names no route needs none: the one basis holds in both tables."""
    by_group: Dict[Any, Any] = {}
    for row in rows:
        group = groups.get((row["source"], row["model_id"]), (row["source"], row["model_id"]))
        by_group.setdefault(group, []).append(row)
    pick_groups = [
        groups.get((pick["source"], pick["model_id"]), (pick["source"], pick["model_id"]))
        for pick in picks
    ]

    def routes_of(group):
        return set().union(*(_route_rows(row, hostable) for row in by_group.get(group, [])), set())

    for pick, group in zip(picks, pick_groups):
        if "route_dimensions" in pick:
            # attach_measurement() already gave each route of this pick its basis.
            continue
        bound = next(
            (route for phrase, route in ROUTE_BOUND.items() if phrase in pick["dimension"]), None
        )
        if bound is None or words is None or len(routes_of(group)) < 2:
            continue
        other = JUMPSTART if bound == BEDROCK else BEDROCK
        # The cut's rows in the other table, by score, unscored last: the standing is against the list.
        table = [
            (candidate, candidate_group)
            for candidate, candidate_group in zip(picks, pick_groups)
            if other in routes_of(candidate_group)
        ]
        score_of = {
            g: max(
                (row["score"] for row in by_group.get(g, []) if row["score"] is not None),
                default=None,
            )
            for _, g in table
        }
        ordered = sorted(
            table, key=lambda item: (score_of[item[1]] is None, -(score_of[item[1]] or 0))
        )
        position = next(index for index, (_, g) in enumerate(ordered) if g == group)
        standing = (
            (HIGHEST if position == 0 else NEXT_HIGHEST) + words + " score" + list_scope(other)
        )
        if score_of[group] is None:
            standing = "no " + words + " score yet; next in the relevance order" + list_scope(other)
        pick["route_dimensions"] = {bound: pick["dimension"], other: standing}


# ---- prioritized rows --------------------------------------------------------------------------

PRIORITIZED_BEDROCK = "bedrock"
PRIORITIZED_SAGEMAKER = "sagemaker"
# The basis of a prioritized row's reason, for the agent only (overview.md Step 3B): the agent writes
# the reason from the model's catalog facts, as for a row the cut added to fill the list.
PRIORITIZED_TAG = (
    "a prioritized row, added beside the ranked picks; no benchmark of this use case ranks it"
)


def _reasoning_standing(row, boards):
    """(board position, -score) on the first prioritized board that scores the row, or None."""
    for position, board in enumerate(boards):
        if row["model_id"] in board.scores:
            return position, -board.scores[row["model_id"]]
    return None


def prioritized_picks(rows, prioritized, boards, groups):
    """(Bedrock picks, SageMaker picks) of references/prioritized-models.md that are in the pool.

    Bedrock: the listed candidates the pool holds, group 1 before group 2, and within a group by their
    first prioritized board score (HLE, then GPQA Diamond), then by relevance; up to
    MAX_PRIORITIZED_BEDROCK, each from another provider, so a group 2 candidate takes a row only when
    group 1 fills fewer. SageMaker: every pinned model the pool holds, in the file's order. A pick is one model
    group, so a model on both routes is taken once."""
    by_id = {(row["source"], row["model_id"]): row for row in rows}
    taken = set()

    def group_of(row):
        return groups.get((row["source"], row["model_id"]), (row["source"], row["model_id"]))

    order = []
    for group in sorted({entry.group for entry in prioritized.bedrock}):
        candidates = [
            by_id[(BEDROCK, entry.model_id)]
            for entry in prioritized.bedrock
            if entry.group == group and (BEDROCK, entry.model_id) in by_id
        ]
        order += sorted(
            (row for row in candidates if _reasoning_standing(row, boards) is not None),
            key=lambda row: _reasoning_standing(row, boards),
        )
        order += sorted(
            (row for row in candidates if _reasoning_standing(row, boards) is None),
            key=_relevance_key,
        )
    bedrock_picks: List[Any] = []
    providers = set()
    for row in order:
        if (
            len(bedrock_picks) >= MAX_PRIORITIZED_BEDROCK
            or row["provider"] in providers
            or group_of(row) in taken
        ):
            continue
        dimension = PRIORITIZED_TAG
        providers.add(row["provider"])
        taken.add(group_of(row))
        bedrock_picks.append(
            {
                "model_id": row["model_id"],
                "model_name": row["model_name"],
                "source": BEDROCK,
                "dimension": dimension,
                "prioritized": PRIORITIZED_BEDROCK,
            }
        )
    sagemaker_picks = []
    for entry in prioritized.sagemaker:
        row = by_id.get((JUMPSTART, entry.model_id))
        if row is None or group_of(row) in taken:
            continue
        taken.add(group_of(row))
        sagemaker_picks.append(
            {
                "model_id": row["model_id"],
                "model_name": row["model_name"],
                "source": JUMPSTART,
                "dimension": PRIORITIZED_TAG,
                "prioritized": PRIORITIZED_SAGEMAKER,
            }
        )
    return bedrock_picks, sagemaker_picks


def regular_size(size, prioritized_count):
    """The regular picks beside `prioritized_count` prioritized rows. The shortlist holds at most as
    many models as an unranked cut (or `size`, when the user asked for more), so past that the
    regular picks give up their last places."""
    return max(0, min(size, max(size, SHORTLIST_SIZE_UNRANKED) - prioritized_count))


def place_prioritized(
    cut, bedrock_picks, sagemaker_picks, rows, groups, hostable, first_count=None
):
    """The cut with the prioritized rows in place. Each table of build_shortlist_table.py lists its
    route's models in cut order, except that the per-hour table lists its fine-tunable rows first, so
    the place in the cut sets the place in the table (with a cost priority, that script puts each
    table in the order of its cost cells instead): the Bedrock picks right after the first regular
    pick with a per-token row; the SageMaker picks, models SageMaker can fine-tune, where the cut's
    fine-tunable pick stands in the priority's order, right after its `first_count` dimension picks.
    So the best model at 10B or fewer that a cost or latency priority puts first stays ahead of
    them, and the other fine-tunable rows follow them. Without `first_count`, they go right before the
    first regular per-hour pick SageMaker cannot fine-tune."""
    by_group: Dict[Any, Any] = {}
    for row in rows:
        by_group.setdefault(
            groups.get((row["source"], row["model_id"]), (row["source"], row["model_id"])), []
        ).append(row)

    def members(pick):
        return by_group.get(
            groups.get((pick["source"], pick["model_id"]), (pick["source"], pick["model_id"])), []
        )

    def routes(pick):
        return set().union(*(_route_rows(row, hostable) for row in members(pick)), set())

    def tunable(pick):
        return any(
            row["source"] == JUMPSTART and row.get("fine_tunable") is True for row in members(pick)
        )

    bedrock_at = next(
        (index + 1 for index, pick in enumerate(cut) if BEDROCK in routes(pick)), len(cut)
    )
    if first_count is not None:
        sagemaker_at = min(first_count, len(cut))
    else:
        sagemaker_at = next(
            (
                index
                for index, pick in enumerate(cut)
                if JUMPSTART in routes(pick) and not tunable(pick)
            ),
            len(cut),
        )
    placed = list(cut)
    # The later place first, so the earlier index still points where it did.
    for at, picks in sorted(
        ((bedrock_at, bedrock_picks), (sagemaker_at, sagemaker_picks)), key=lambda item: -item[0]
    ):
        placed[at:at] = picks
    return placed


@dataclass(frozen=True)
class PrioritizedStanding:
    """A prioritized pick of the cut that the ordering board scores, with what decides the standings
    it counts in: the tables that show it, whether SageMaker can fine-tune it, and whether a per-hour
    record of it is at 10B parameters or fewer."""

    score: float
    routes: frozenset
    tunable: bool
    small: bool


@dataclass(frozen=True)
class RankedPool:
    """The ordered rows of a run with its two indexes, for the facts of a pick's model group:
    `groups` is group_index() and `hostable` is hostable_index()."""

    rows: list
    groups: dict
    hostable: dict

    def members(self, pick):
        """The rows of the pick's model group: its record on each route."""
        group = _group_of(pick, self.groups)
        return [row for row in self.rows if _group_of(row, self.groups) == group]

    def score(self, pick):
        """The pick's score on the ordering board, or None. A newest version has its predecessor's."""
        return max(
            (row["score"] for row in self.members(pick) if row["score"] is not None), default=None
        )

    def standing(self, pick):
        members = self.members(pick)
        return PrioritizedStanding(
            score=self.score(pick),
            routes=frozenset().union(*(_route_rows(row, self.hostable) for row in members)),
            tunable=_group_fine_tunable(pick, self.rows, self.groups),
            small=any(row["source"] == JUMPSTART and _small(row) for row in members),
        )


# Each scope of a "highest ..." standing, with the test of a prioritized pick that the scope counts.
TOP_STANDINGS = (
    (POOL_SCOPE, lambda other: True),
    (PER_TOKEN_SCOPE, lambda other: BEDROCK in other.routes),
    (SMALL_SCOPE, lambda other: other.small),
    (TUNE_SUFFIX, lambda other: other.tunable),
    (list_scope(BEDROCK), lambda other: BEDROCK in other.routes),
    (list_scope(JUMPSTART), lambda other: JUMPSTART in other.routes),
)


def _standing_below(text, score, prioritized):
    """`text` with a top standing that a prioritized pick outscores in its next-highest form: "highest
    <words> score in the pool" becomes "next-highest <words> score in the pool". `text` is a pick's
    tag or the standing of its other row, and `score` is the pick's score. A text with no top standing
    comes back as given. So does a standing that no prioritized pick of its scope outscores: an equal
    score leaves "highest" true."""
    stem, rank_word, standing = text.rpartition(HIGHEST)
    in_scope = next(
        (counted for scope, counted in TOP_STANDINGS if standing.endswith(" score" + scope)), None
    )
    if not rank_word or (stem + rank_word).endswith(NEXT_HIGHEST) or in_scope is None:
        return text
    if not any(in_scope(other) and other.score > score for other in prioritized):
        return text
    return stem + NEXT_HIGHEST + standing


def _counted(pick, score, prioritized):
    """`pick` with its tag and the standing of its other row as _standing_below() gives them. A pick
    with no score claims no standing and comes back as given."""
    if score is None:
        return pick
    counted = {**pick, "dimension": _standing_below(pick["dimension"], score, prioritized)}
    if "route_dimensions" in pick:
        counted["route_dimensions"] = {
            route: _standing_below(standing, score, prioritized)
            for route, standing in pick["route_dimensions"].items()
        }
    return counted


def count_prioritized_in_standings(cut, pool):
    """The cut with each regular pick's top standing true of the list the user reads. compose_cut()
    takes the regular picks from the rows without the prioritized picks, so its "highest ..." tags do
    not count them. A prioritized pick with a higher score makes such a tag false of the list, and
    _counted() gives that tag its next-highest form. `pool` is the RankedPool of the run. A
    prioritized pick with no score on the ordering board outscores no pick."""
    prioritized = [
        pool.standing(pick)
        for pick in cut
        if pick.get("prioritized") and pool.score(pick) is not None
    ]
    if not prioritized:
        return cut
    return [
        pick if pick.get("prioritized") else _counted(pick, pool.score(pick), prioritized)
        for pick in cut
    ]


def named_as_the_tables_show(cut, records, groups):
    """The cut with each pick named as build_shortlist_table.py names its rows: a model group with a
    Bedrock record shows the Bedrock name (Nova 2 Lite, not the hub's Nova 2.0 Lite), so the cut, the
    tables, and the agent's reasons name one model one way (get_catalog.display_record)."""
    bedrock_names: Dict[Any, Any] = {}
    for record in records:
        if record["source"] == BEDROCK and record.get("model_name"):
            bedrock_names.setdefault(
                groups.get(
                    (record["source"], record["model_id"]), (record["source"], record["model_id"])
                ),
                record["model_name"],
            )
    named = []
    for pick in cut:
        name = bedrock_names.get(
            groups.get((pick["source"], pick["model_id"]), (pick["source"], pick["model_id"]))
        )
        named.append({**pick, "model_name": name} if name else pick)
    return named


def cut_record(catalog, decision, cut, superseded, size, priority, use_case):
    """What build_shortlist_table.py --cut-file reads: the catalog's identity, the priority, and the picks."""
    return {
        "hub_name": catalog.get("hub_name"),
        "region": catalog.get("region"),
        "constraints": catalog.get("constraints"),
        "use_case": use_case,
        "board": decision["board"],
        "size": size,
        "priority": priority,
        "models": cut,
        "superseded": superseded,
    }


def write_cut_file(path, record):
    """Write the cut through a temporary file of this process, then rename it, so a reader never sees
    a partial cut and two runs never share a temporary file; a failed write removes its temporary.
    """
    path = Path(path)
    temporary = path.with_name(path.name + "." + str(os.getpid()) + ".tmp")
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def relevance_note(hits, relevance_picks, fallback=False):
    """The line that says why no pick came from the terms when cards do mention them, or None.
    `fallback` is the decision's: the board stands in for a use case no board measures."""
    if relevance_picks or not hits:
        return None
    counted = (
        "1 model card or description mentions"
        if hits == 1
        else str(hits) + " model cards or descriptions mention"
    )
    if fallback:
        return (
            counted
            + " the terms. No benchmark measures this use case, so the general-knowledge benchmark "
            "orders the cut, and a card that mentions the terms adds no pick; do not say that no card mentions them."
        )
    return (
        counted + " the terms. The benchmark that orders the cut measures the use case itself, "
        "so a card that mentions the terms adds no pick; do not say that no card mentions them."
    )


def measured_picks_of(priority):
    """The PRIORITY_ORDER keys of `priority` that read the Hub's hosting benchmarks."""
    return [key for key in PRIORITY_ORDER[priority] if key.startswith(("measured_", "knee_"))]


def measured_pick_note(priority, workload, source, cut, decision, measured_winner=False):
    """The line that says why a cut has no measured per-hour pick of its priority, or None.
    `measured_winner` is whether the pool had one (the cut may list that model under another tag).
    """
    if source == BEDROCK or measured_winner or any("instance_type" in pick for pick in cut):
        return None
    if priority == "accuracy":
        # The accuracy cut stands on scores alone without its per-hour trade-off pick; say only why it is missing.
        if workload is None:
            return "No --workload was given, so the cut has no per-hour trade-off pick (score against measured cost)."
        if decision["board"] is None:
            return None
        return (
            "No per-hour model with a Hub hosting benchmark for "
            + workload
            + " on an instance type priced in the "
            "region gives up score for a lower cost, so the cut has no per-hour trade-off pick."
        )
    if workload is None:
        return (
            "No --workload was given, so the per-hour pick for " + priority + " is the size pick, "
            "inferred from 10B parameters or fewer, not measured."
        )
    if decision["board"] is None:
        return (
            "No benchmark orders the cut, so it has no measured per-hour pick for " + priority + "."
        )
    return (
        "No per-hour model within "
        + str(MEASURED_SCORE_TOLERANCE)
        + " points of the highest per-hour score, and no measured "
        "trade-off, has a Hub hosting benchmark for "
        + workload
        + (" on an instance type priced in the region" if priority == "cost" else "")
        + ", so the size pick, inferred from 10B parameters or fewer, stands in."
    )


def other_row_line(pick):
    """For a pick on both routes whose dimension holds on one of them: the basis of its other row's reason."""
    for route, standing in (pick.get("route_dimensions") or {}).items():
        if standing != pick["dimension"]:
            return "; its " + ROUTE_LABELS[route] + " row: " + standing
    return ""


KEPT_ON_BEDROCK_TEXT = (
    "Left off for the version Bedrock serves, a newer version on SageMaker only: "
)


def render_cut(cut, superseded, note=None, ceiling=None, no_hosting=()):
    lines = [
        "",
        "Shortlist ("
        + str(len(cut))
        + " models, chosen by this script. Keep its order. Each line ends "
        "with how the script picked the model (never shown to the user), the basis of its Why it's here: "
        "pass build_shortlist_table.py a --why per row saying why the model fits the user's use case; "
        "a model on both routes with a dimension of one route has its other row's basis listed):",
    ]
    lines += [
        str(position)
        + ". "
        + pick["model_name"]
        + " ("
        + pick["source"]
        + ", "
        + pick["model_id"]
        + "): "
        + pick["dimension"]
        + other_row_line(pick)
        for position, pick in enumerate(cut, start=1)
    ]
    tunable = [pick["model_name"] for pick in cut if pick.get("fine_tunable")]
    lines.append(
        "SageMaker can fine-tune (the same model on either route counting): "
        + ("; ".join(tunable) if tunable else "none")
        + "."
    )
    if note:
        lines.append(note)
    older = [
        entry
        for entry in superseded
        if not entry.get("held_for_pin") and not entry.get("kept_on_bedrock")
    ]
    held = [entry for entry in superseded if entry.get("held_for_pin")]
    on_the_hub = [entry for entry in superseded if entry.get("kept_on_bedrock")]
    if older:
        lines.append(
            "Left off as dominated, an older version: "
            + "; ".join(
                entry["model_name"] + " (superseded by " + entry["superseded_by"] + ")"
                for entry in older
            )
            + "."
        )
    if held:
        # A pin holds back the other versions of its line, a newer one included: saying "an older version"
        # would be false, and the user is never told a model is pinned.
        lines.append(
            "Left off for a model of the same line on this list: "
            + "; ".join(
                entry["model_name"] + " (kept: " + entry["superseded_by"] + ")" for entry in held
            )
            + "."
        )
    if on_the_hub:
        lines.append(
            KEPT_ON_BEDROCK_TEXT
            + "; ".join(
                entry["model_name"]
                + " ("
                + (
                    "SageMaker instance " + entry["default_instance"] + "; "
                    if entry.get("default_instance")
                    else ""
                )
                + "kept: "
                + entry["superseded_by"]
                + ")"
                for entry in on_the_hub
            )
            + "."
        )
    if ceiling:
        lines.append(
            ceiling["assumption"]
            + (
                " Left off as over the ceiling: "
                + "; ".join(
                    entry["model_name"] + " (" + entry["size"] + ")" for entry in ceiling["removed"]
                )
                + "."
                if ceiling["removed"]
                else ""
            )
        )
    if no_hosting:
        lines.append(
            NO_HOSTING_OPTION_TEXT + "; ".join(entry["model_name"] for entry in no_hosting) + "."
        )
    return "\n".join(lines)


# ---- output ------------------------------------------------------------------------------------


def order_text(decision):
    if decision.get("no_board") and decision.get("task"):
        return TASK_ORDER_TEXT.format(tasks=", ".join(decision["task"]["tasks"]))
    if decision.get("no_board"):
        return RECENCY_ORDER_TEXT
    if decision["board"] is None:
        return RELEVANCE_ORDER_TEXT
    return (
        "Order: models with a "
        + decision["title"]
        + " score first, by that score; then the unscored models, "
        + RELEVANCE_TEXT
        + " An unscored model's quality is unknown, not low."
    )


def decision_text(decision, use_case):
    counts = "; ".join(
        entry["title"] + " " + str(entry["scored"]) + "/" + str(entry["eligible"])
        for entry in decision["boards"]
    )
    stage = (
        " (before version removal)"
        if decision.get("coverage_stage") == "before_supersession"
        else ""
    )
    text = "Decision: use case " + use_case + "; "
    if decision.get("no_board"):
        # The use-case row names no board (`non_text`): no benchmark is counted, and none orders the cut.
        return text + "no benchmark measures this use case, so no benchmark orders this cut."
    if decision.get("fallback"):
        text += (
            "no benchmark measures this use case, so the general-knowledge benchmark stands in; "
        )
    text += "scored filtered models per benchmark" + stage + ": " + counts + ". "
    if decision["board"] is None:
        return (
            text
            + "No benchmark covers the cut ("
            + str(MIN_SCORED)
            + " scored filtered models), so no benchmark orders this cut."
        )
    return text + "Ordered on " + decision["title"] + "."


def _cell(value):
    return html.escape(value, quote=False).replace("|", "\\|").replace("\n", " ")


def render_markdown(rows, terms, decision, use_case):
    lines = [
        decision_text(decision, use_case),
        "",
        "| # | Model | Source | Model ID | Score | Relevance | Created |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            "| {rank} | {name} | {source} | {model_id} | {score} | {relevance} | {created} |".format(
                rank=row["rank"],
                name=_cell(row["model_name"]),
                source=row["source"],
                model_id=_cell(row["model_id"]),
                score=("%g" % row["score"]) if row["score"] is not None else "—",
                relevance=row["relevance"] if row["relevance"] is not None else "none",
                created=(row["created"] or "unknown")[:10],
            )
        )
    lines.append("")
    lines.append(order_text(decision) + " Terms: " + ", ".join(terms) + ".")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Order the saved catalog for a shortlist cut.")
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument(
        "--use-case",
        required=True,
        help="a key of references/use-case-benchmarks.md, none included",
    )
    parser.add_argument(
        "--term",
        action="append",
        default=[],
        help="one domain word from the user's description; repeatable",
    )
    parser.add_argument("--region")
    parser.add_argument("--source", choices=SOURCES)
    parser.add_argument("--top", type=int)
    parser.add_argument(
        "--no-search",
        action="store_true",
        help="skip Hub Search; order hub models without relevance",
    )
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument(
        "--priority",
        choices=PRIORITIES,
        default="accuracy",
        help="what the user optimizes for; orders the cut's first picks",
    )
    parser.add_argument(
        "--workload",
        choices=WORKLOADS,
        help="the kind of request the Hub's hosting benchmarks measured that is closest to the use case; "
        "it adds the measured per-hour picks of the priority: for accuracy the trade-off "
        "(score against cost) pick, for cost, latency, or throughput that goal's picks",
    )
    parser.add_argument(
        "--cut-size", type=int, help="models in the cut; 5 when a board orders, 8 when none does"
    )
    parser.add_argument(
        "--max-parameters",
        type=float,
        metavar="B",
        help="the user's size ceiling in billions of parameters; drops the per-hour models above it",
    )
    parser.add_argument(
        "--no-fine-tune",
        action="store_true",
        help="the user ruled fine-tuning out; the cut adds no fine-tunable pick "
        "(the pinned SageMaker models still show)",
    )
    parser.add_argument(
        "--cut-file", type=Path, help="write the cut for build_shortlist_table.py --cut-file"
    )
    args = parser.parse_args(argv)
    try:
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        validate_catalog(catalog)
        terms = clean_terms(args.term)
        use_cases = load_use_cases(REFERENCES_PATH)
        if args.use_case not in use_cases:
            raise ValueError(
                "unknown use case "
                + args.use_case
                + "; use a key of use-case-benchmarks.md: "
                + ", ".join(use_cases)
            )
        identities = load_identities(REFERENCES_PATH)
        # No board measures the `none` use cases, so the board its row names stands in for one.
        fallback = args.use_case == NO_USE_CASE
        boards = load_boards(REFERENCES_PATH, keys=use_cases[args.use_case], identities=identities)
        records = [
            r for r in catalog["candidates"] if args.source is None or r["source"] == args.source
        ]
        prioritized = load_prioritized(REFERENCES_PATH)
        pinned = frozenset(entry.model_id for entry in prioritized.sagemaker)
        # A base model nothing can host or call is no choice on any path (the user can still name it).
        records, no_hosting = apply_hosting_filter(records, catalog, identities, pinned)
        # The ceiling first: a newer model over it is no choice, so it never pushes out an older one that fits.
        records, over_ceiling = apply_size_ceiling(records, args.max_parameters)
        # A row that names no board (`non_text`, the generation and speech rows): no benchmark is
        # counted, and the cut is the recency order, by task first for a row of task-providers.md.
        no_board = not use_cases[args.use_case]
        task = load_task_providers(REFERENCES_PATH).get(args.use_case) if no_board else None
        decision = {
            **coverage(records, boards),
            "coverage_stage": "before_supersession",
            "fallback": fallback,
            "no_board": no_board,
            "task": (
                {"tasks": list(task.tasks), "providers": list(task.providers)} if task else None
            ),
        }
        prioritized_boards = load_boards(
            REFERENCES_PATH, keys=PRIORITIZED_BOARDS, identities=identities
        )
        # A newer version always replaces an older one of the same family and size, whatever their
        # scores, so the shortlist never shows two versions of one model. A newest version the board has
        # not scored takes its scored predecessor's place in the order, so the line stays recommended.
        # The pins are starting points to fine-tune: for a user who ruled fine-tuning out they are not
        # shown, and their family follows the usual version removal.
        records, superseded = supersede(records, pinned=pinned)
        # The output names each removal's direct replacement (one family and size); the standing follows
        # a replacement that was itself removed to the model that stayed.
        inherited = inherited_scores(chain_replacements(superseded), records, decision["scores"])
        if args.cut_size is not None and args.cut_size < 1:
            raise ValueError("--cut-size must be at least 1")
        relevance = {}
        search_requested = not args.no_search and args.source != BEDROCK
        if search_requested:
            validate_sdk_versions()
            region = args.region or catalog.get("region")
            sm_client = boto3.client("sagemaker", region_name=region)
            relevance.update(
                search_relevance(sm_client, catalog.get("hub_name") or "SageMakerPublicHub", terms)
            )
        if args.source != JUMPSTART:
            relevance.update(bedrock_relevance(catalog, terms))
        eligible = {**catalog, "candidates": records}
        rows = rank(eligible, terms, relevance, decision, args.source, inherited)
        size = args.cut_size or (
            SHORTLIST_SIZE_RANKED if decision["board"] else SHORTLIST_SIZE_UNRANKED
        )
        # On a board's order, whether the board measures the use case or stands in for one, a card that
        # mentions the terms is weaker evidence than a score (a recipe in a sample prompt): the scores
        # fill the cut. With no board the cut is the relevance order itself, or the recency order
        # when the use case names no board.
        relevance_picks = 0 if decision["board"] is not None else MAX_RELEVANCE_PICKS
        groups, hostable = group_index(eligible, identities), hostable_index(eligible)
        bedrock_picks, sagemaker_picks = prioritized_picks(
            rows, prioritized, prioritized_boards, groups
        )
        picked = {
            groups.get((pick["source"], pick["model_id"]))
            for pick in bedrock_picks + sagemaker_picks
        }
        regular_rows = [
            row for row in rows if groups.get((row["source"], row["model_id"])) not in picked
        ]
        covered = sum(
            _group_fine_tunable(pick, rows, groups) for pick in bedrock_picks + sagemaker_picks
        )
        # The measured per-hour picks of a cost, latency, or throughput priority: the Hub's hosting
        # benchmarks of the user's workload and, for cost, the Price List's hourly prices.
        measured = (
            measured_index(eligible, args.workload)
            if measured_picks_of(args.priority) and args.source != BEDROCK
            else {}
        )
        # A Price List that cannot be read (no credentials, no pricing:GetProducts permission, no network)
        # leaves out the picks that need its prices, never the shortlist: the price note says which.
        price_notes = []
        prices = None
        if measured and any(
            key.endswith("_cost_sagemaker") for key in measured_picks_of(args.priority)
        ):
            candidates = measured_candidates(regular_rows, measured)
            concurrency = shared_concurrency(candidates, measured)
            types = {
                instance_type
                for row in candidates
                for instance_type, entry in measured[row["model_id"]]
                if entry["concurrency"] == concurrency
            }
            try:
                prices = read_hourly_prices(
                    boto3.Session(), args.region or catalog.get("region"), types
                )
            except (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError) as error:
                price_notes.append(
                    "The Price List could not be read for per-hour prices ("
                    + " ".join(str(error).split())
                    + "), so the cut has no per-hour cost pick."
                )
        # The per-token route's cost picks read the published Bedrock prices of the scored Bedrock rows,
        # a newest version standing on its predecessor's score included.
        bedrock_prices = None
        scored_ids = {
            row["model_id"]
            for row in regular_rows
            if row["source"] == BEDROCK and row["score"] is not None
        }
        scored_bedrock = [
            record
            for record in records
            if record["source"] == BEDROCK and record["model_id"] in scored_ids
        ]
        if scored_bedrock and any(
            key in BEDROCK_COST_PICKS for key in PRIORITY_ORDER[args.priority]
        ):
            try:
                bedrock_prices = read_bedrock_prices(
                    boto3.Session(), args.region or catalog.get("region"), scored_bedrock
                )
            except (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError) as error:
                price_notes.append(
                    "The Price List could not be read for per-token prices ("
                    + " ".join(str(error).split())
                    + "), so the cut has no per-token cost pick and the highest per-token score stands in."
                )
        price_note = " ".join(price_notes) or None
        cut, first_count = compose_cut(
            regular_rows,
            decision,
            groups,
            regular_size(size, len(bedrock_picks) + len(sagemaker_picks)),
            args.priority,
            relevance_picks,
            hostable,
            boards=boards,
            fine_tunable_covered=covered,
            # A one-model cut (--cut-size 1) keeps its top pick: replacing it would drop the
            # model the cut is for. `size` is the whole cut here; compose_cut gets the
            # regular places left beside the prioritized rows.
            keep_fine_tunable=not args.no_fine_tune and size >= 2,
            fine_tune_ruled_out=args.no_fine_tune,
            return_first_count=True,
            measured=measured,
            prices=prices,
            bedrock_prices=bedrock_prices,
            bedrock_latency_rank=(
                load_bedrock_latency_rank(REFERENCES_PATH)
                if any(key in BEDROCK_LATENCY_PICKS for key in PRIORITY_ORDER[args.priority])
                and args.source != JUMPSTART
                else None
            ),
        )
        top_score = (route_top(regular_rows, JUMPSTART, hostable) or {}).get("score")
        winners = (
            measured_picks(
                measured_candidates(regular_rows, measured), measured, "", top_score, prices
            )
            if top_score is not None
            else {}
        )
        winner = any(winners.get(key, (None,))[0] for key in measured_picks_of(args.priority))
        measured_note = measured_pick_note(
            args.priority, args.workload, args.source, cut, decision, measured_winner=winner
        )
        cut = place_prioritized(
            cut, bedrock_picks, sagemaker_picks, rows, groups, hostable, first_count
        )
        cut = count_prioritized_in_standings(cut, RankedPool(rows, groups, hostable))
        cut = named_as_the_tables_show(cut, eligible["candidates"], groups)
        cut = with_fine_tunable(cut, rows, groups)
        if args.cut_file is not None:
            record = cut_record(
                catalog, decision, cut, superseded, size, args.priority, args.use_case
            )
            record["size_ceiling"] = size_ceiling_record(args.max_parameters, over_ceiling)
            record["no_hosting_option"] = no_hosting
            record["workload"] = args.workload
            write_cut_file(args.cut_file, record)
    except (OSError, ValueError, UnsupportedSdkError) as error:
        print("Error: " + " ".join(str(error).split()), file=sys.stderr)
        return 1
    except (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError) as error:
        print(
            "Error: Hub Search failed: "
            + " ".join(str(error).split())
            + " (pass --no-search to order without relevance)",
            file=sys.stderr,
        )
        return 1
    hits = sum(row["relevance"] is not None for row in rows)
    note = relevance_note(
        hits, relevance_picks, fallback=decision["fallback"] and decision["board"] is not None
    )
    shown = rows[: args.top] if args.top and args.top > 0 else rows
    if args.format == "json":
        payload = {
            "use_case": args.use_case,
            "decision": decision,
            "order": order_text(decision),
            "terms": terms,
            "relevance_hits": hits,
            "relevance_note": note,
            "rows": shown,
            "cut": cut,
            "cut_size": size,
            "priority": args.priority,
            "superseded": superseded,
            "size_ceiling": size_ceiling_record(args.max_parameters, over_ceiling),
            "no_hosting_option": no_hosting,
            "measured_note": measured_note,
            "price_note": price_note,
        }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(render_markdown(shown, terms, decision, args.use_case))
        if hits == 0:
            print(
                "No model card or description in the filtered catalog mentions these terms, so the relevance order is newest, then name."
            )
        print(
            render_cut(
                cut,
                superseded,
                note,
                size_ceiling_record(args.max_parameters, over_ceiling),
                no_hosting,
            )
        )
        if measured_note:
            print(measured_note)
        if price_note:
            print(price_note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
