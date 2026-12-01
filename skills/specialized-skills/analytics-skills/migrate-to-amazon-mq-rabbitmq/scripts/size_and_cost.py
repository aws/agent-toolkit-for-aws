#!/usr/bin/env python3
"""Size an Amazon MQ for RabbitMQ target and estimate the monthly cost change.

Usage: python3 size_and_cost.py --input plan-inputs.json [-o sizing-and-cost.json]
                                [--prices index.json] [--secrets-prices secrets-index.json]
Exit codes: 0 = OK, 2 = invalid, unreadable or too large input, or Python older than 3.10,
            3 = the workload (with one node down) or the message store exceeds the largest instance,
            4 = the requested target.instance is below range.lower_bound (too small even with its
                limits raised); error names the smallest size that holds the workload.

Deterministic: same input, same output. No network access, no environment access, no
subprocesses. Limits come from ../assets/rabbitmq-m7g-limits.json (default and maximum resource
limits and disk per node for each m7g instance, from the Amazon MQ for RabbitMQ sizing guidelines, default
limits, maximum limits and instance types pages); sizing.limits_source cites its dates and pages.
Prices come only from --prices: the Region's AWS Price List offer file for Amazon MQ, which the
caller downloads from OFFER_URL (a public HTTPS GET, no credentials). Its products must all be
for the input region. A rate the file does not list, or lists twice with different prices, is
missing, never guessed. A price file that is unreadable, too large, malformed or for another
Region is not used: the sizing still runs and cost.price_file_error says why there is no figure.
--secrets-prices takes the Region's AWSSecretsManager offer file (SECRETS_OFFER_URL) under the
same rules; it prices cost.secrets, present only when the input has secrets_manager.
A Region whose offer file lists no RabbitMQ m7g instance does not offer RabbitMQ 4 on m7g:
cost.m7g_offered_in_region is false and cost.reason says the broker cannot be created there.

Sizing rule (Amazon MQ for RabbitMQ sizing guidelines, default and maximum resource limits):
the output gives a range. range.upper_bound is the smallest m7g instance whose DEFAULT sizing
limits (connections, channels, queues, exchanges, vhosts) hold the workload; its limits_to_raise lists any flat limit the workload is above
(consumers per channel, message size: the same on every size), which must still be set in the
broker configuration.
range.lower_bound is the smallest whose MAXIMUM limits hold it, with its limits_to_raise
(configuration key and value for each limit above its default).
recommended_instance is the upper bound; when no size holds the workload on its defaults, it is
the largest m7g size with its limits raised, so more load never gives a smaller recommendation.
Stay there until a load test of the workload validates a smaller size, down to the lower bound.
Connections and channels are per node, so on a 3-node cluster they are compared as
ceil(need / 3), and both bounds must also hold them with one node down, as ceil(need / 2) on the
2 nodes that stay up (maintenance restarts one node at a time and its clients reconnect to the
others). mq.m7g.medium is skipped unless allow_test_instance is true (the guidelines recommend
it for testing only).
If the current message store is given, the instance must also hold it on every node (quorum
queues keep a copy per node) plus the disk alarm headroom; StorageSize is set in 5 GB steps when
the default disk is too small. Throughput is not part of the sizing; the target must be
load-tested. Sizing never reads prices: cost describes only the costed instance.

limits_to_raise and node_failure_headroom (top level) are for the costed instance:
target.instance when given, else recommended_instance. Its headroom is checked against the
limits it runs with: the default, or the raise_to of its limits_to_raise entry for connections
or channels (limits_checked "configured"), so a raise to exactly the need shows no spare. When
target.instance is given and differs from recommended_instance, the storage, limits_to_raise and
node_failure_headroom checks describe that instance; one below range.lower_bound exits 4.
smaller_sizes_to_validate lists each size from range.lower_bound up to (not including)
recommended_instance, the sizes a load test can validate, smallest first, as {instance,
limits_to_raise, storage_size_gb, storage_size_for_margin_gb, and margin_warning when the disk
leaves under 10 GB above the disk alarm limit}: its limits_to_raise (the same entries as the
top-level one; connections and channels with one node down on a cluster), the StorageSize its
test broker needs (null when the default disk holds the store, or no store is given) and the
margin step (null when none applies or none fits). All are what a re-run with only
target.instance set to that size gives in sizing.limits_to_raise and sizing.storage; a re-run
that also sets target.storage_gb_per_node describes that requested disk instead (or exits 2
when the size cannot take it). why_smaller_sizes_need_raised_limits gives the raises and the
StorageSize as text lines per size: one per raise, then one storage line when a StorageSize is
needed.

Cost rule: monthly = broker count x (hourly rate x hours (a cluster rate already covers all 3
                   nodes) + nodes x GB per node x EBS rate (storage is billed per node)).
cost.formula spells it out with every rate and count, so it reproduces cost.target.total_monthly.
USD list prices (on-demand), 730 hours per month. Money amounts (the *_monthly fields,
cost.change.monthly and .percent, and cost.secrets.monthly) are strings with exactly two
decimals, such as "739.10". Without --prices, or when the offer file lacks
a target rate, cost.computed is false and cost gives the pricing page and Pricing Calculator
links with the exact calculator inputs. A missing source rate leaves cost.source uncomputed and
no cost.change.

Input (JSON):
{
  "region": "us-east-1",
  "deployment_mode": "CLUSTER_MULTI_AZ" | "SINGLE_INSTANCE",
  "allow_test_instance": false,
  "workload": {"connections": 400, "channels": 800, "queues": 120, "exchanges": 20,
               "vhosts": 1, "consumers_per_channel": 1, "max_message_bytes": 262144,
               "current_store_gb": 12},
  "source_brokers": [{"name": "orders", "instance": "mq.m5.large",
                      "deployment_mode": "ACTIVE_STANDBY_MULTI_AZ",
                      "storage_type": "efs", "storage_gb": 20, "crdr": false}],
  "target": {"instance": "mq.m7g.large", "broker_count": 1, "storage_gb_per_node": 20},
  "secrets_manager": {"new_secrets": 4}
}
Only workload.connections and workload.queues are required. workload.exchanges counts the
application's exchanges; RabbitMQ counts every exchange against cluster_exchange_limit, so the
sizing adds the 7 built-in exchanges of each vhost (workload.vhosts, 1 when not given) and says
so in sizing.assumptions; inputs_echo keeps the number given. Any other field name is ignored
with a WARN line on stderr naming where it is and the closest allowed name, and an input_warnings
entry {field, path, did_you_mean}; the exit code is what the rest of the input gives (the warnings
are also on an exit-2 -o error document and the exit-3 and exit-4 documents). Past the first 100
names only their count is given (input_warnings_omitted). Fix the name and re-run before using
the result.
current_store_gb is the store usage at peak backlog (broker-parameters.md section 1 orders its
sources), not the allocated or EFS storage of the source brokers
(source_brokers[].storage_gb, used only for the source cost). For a self-managed RabbitMQ
source it is one copy of the cluster backlog: each queue counted once, not once per replica or
per node. Leave source_brokers empty for a self-managed source: it has no Amazon MQ price, so
cost.source lists no brokers and there is no cost.change.
secrets_manager is given with simple authentication, or for the admin kept with OAuth 2.0 (not
with OAuth 2.0 only): new_secrets counts the secrets the plan creates (the admin and one per
application user, each only if new; secrets that already exist cost nothing new). cost.secrets =
new_secrets x the secret-month rate, its own line, not in cost.target or cost.change; API calls
are billed separately and not estimated.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
import unicodedata
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, NoReturn

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(2)

SKILL_ROOT = Path(__file__).resolve().parent.parent
ASSETS = SKILL_ROOT / "assets"
LIMITS_FILE = ASSETS / "rabbitmq-m7g-limits.json"
OFFER_URL = (
    "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonMQ/current/{region}/index.json"
)
SECRETS_OFFER_URL = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSSecretsManager/current/{region}/index.json"
PRICING_PAGE = "https://aws.amazon.com/amazon-mq/pricing/"
SECRETS_PRICING_PAGE = "https://aws.amazon.com/secrets-manager/pricing/"
SECRET_RATE = "Secrets Manager secret-month"
MAX_SECRETS = 10_000
PRICING_CALCULATOR = "https://calculator.aws/"
HOURS_PER_MONTH = 730

MAX_INPUT_BYTES = 1024 * 1024
MAX_PRICES_BYTES = 8 * 1024 * 1024
MAX_PRODUCTS = 5000
MAX_COUNT = 100_000_000
MAX_GB = 1_000_000
REGION_RE = re.compile(r"[a-z]{2}(-[a-z]+)+-[0-9]{1,2}")  # used with fullmatch
TARGET_MODES = ("CLUSTER_MULTI_AZ", "SINGLE_INSTANCE")
SOURCE_MODES = ("ACTIVE_STANDBY_MULTI_AZ", "SINGLE_INSTANCE")
WORKLOAD_INT_FIELDS = (
    "connections",
    "channels",
    "queues",
    "exchanges",
    "vhosts",
    "consumers_per_channel",
    "max_message_bytes",
)
PER_NODE_FIELDS = ("connections", "channels")
# Message size and consumers per channel have the same default and maximum on every m7g size, so
# they never drive the instance choice; they only decide whether the limit must be raised.
FLAT_LIMIT_FIELDS = ("max_message_bytes", "consumers_per_channel")
SIZING_FIELDS = tuple(k for k in WORKLOAD_INT_FIELDS if k not in FLAT_LIMIT_FIELDS)
REQUIRED_WORKLOAD = ("connections", "queues")
# The field names plan-inputs.json may use; any other is ignored and listed in input_warnings.
INPUT_FIELDS = (
    "region",
    "deployment_mode",
    "allow_test_instance",
    "workload",
    "source_brokers",
    "target",
    "secrets_manager",
)
SOURCE_FIELDS = ("name", "instance", "deployment_mode", "storage_type", "storage_gb", "crdr")
TARGET_FIELDS = ("instance", "broker_count", "storage_gb_per_node")
GIB_IN_GB = Decimal("1.073741824")
# Free disk per node to keep above the disk alarm limit at the peak store: the Amazon MQ for
# RabbitMQ configurable storage best practice treats more than 10 GB as no action needed
# (best-practices-configurable-storage.html, checked 2026-11-06).
STORAGE_MARGIN_GB = 10
STORAGE_PRACTICE = (
    "https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/"
    "best-practices-configurable-storage.html"
)
# Resource limit -> Amazon MQ for RabbitMQ configuration key (resource limit configuration page).
CONFIG_KEYS = {
    "connections": "connection_max",
    "channels": "channel_max_per_node",
    "queues": "cluster_queue_limit",
    "exchanges": "cluster_exchange_limit",
    "vhosts": "vhost_max",
    "consumers_per_channel": "consumer_max_per_channel",
    "max_message_bytes": "max_message_size",
}
LIMIT_SCOPE = {"consumers_per_channel": "channel", "max_message_bytes": "message"}
# Every vhost gets these exchanges when it is created, and cluster_exchange_limit counts them
# (rabbit_vhost declare_default_exchanges, RabbitMQ 4.3): "", amq.direct, amq.topic, amq.match,
# amq.headers, amq.fanout and amq.rabbitmq.trace.
BUILTIN_EXCHANGES_PER_VHOST = 7
# Flat limit -> (output key, name in the action, what to do above the maximum, output key suffix).
FLAT_LIMITS = {
    "max_message_bytes": (
        "message_size",
        "max_message_size",
        (
            "larger than the maximum message size; store the payload elsewhere (for example "
            "Amazon S3) and send a reference"
        ),
        "_bytes",
    ),
    "consumers_per_channel": (
        "consumers_per_channel",
        "consumers_per_channel",
        "above the consumers_per_channel maximum; spread the consumers over more channels",
        "",
    ),
}
# Offer file deploymentOption -> deployment mode, per engine.
OFFER_MODES = {
    "RabbitMQ": {"Single-AZ": "SINGLE_INSTANCE", "Multi-AZ": "CLUSTER_MULTI_AZ"},
    "ActiveMQ": {"Single-AZ": "SINGLE_INSTANCE", "Multi-AZ": "ACTIVE_STANDBY_MULTI_AZ"},
}
# Broker Storage usagetype without its Region prefix -> rate key.
OFFER_STORAGE = {
    "TimedStorage-RabbitMQ-ByteHrs": "rabbitmq ebs",
    "TimedStorage-EBS-ByteHrs": "activemq ebs",
    "TimedStorage-ByteHrs": "activemq efs",
}
# The lowest real Broker Instances rate in any Region's offer file is about 0.027 USD per hour
# (2026-09-11); a rate below this floor is not a real instance price.
MIN_INSTANCE_RATE = Decimal("0.001")
# The Multi-AZ RabbitMQ product is the 3-node cluster: its usagetype names the 3 nodes, as in
# "USE1-RabbitMQ-3-InstanceUsage:mq.m7g.large" (single instance: "RabbitMQ-Single-InstanceUsage").
# A Multi-AZ usagetype that names another RabbitMQ instance usage (a per-node SKU such as
# "RabbitMQ-1-InstanceUsage") is not the cluster rate; one in another naming is taken as is.
RABBITMQ_USAGE = re.compile(r"RabbitMQ-([^-:]+)-InstanceUsage:")
AMBIGUOUS = object()
# At most this many unknown field names get a WARN line and an input_warnings entry; the rest are
# counted in input_warnings_omitted and one more WARN line.
MAX_INPUT_WARNINGS = 100


class InputError(ValueError):
    """Raised for any malformed input; reported and mapped to exit code 2. run() sets
    input_warnings and input_warnings_omitted to the input's unknown-field warnings."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        self.input_warnings: list[dict[str, Any]] = []
        self.input_warnings_omitted = 0


def money(value: Decimal | int | float) -> str:
    """Round to cents, half up, only at the end. A string with exactly two decimals ("739.10"),
    because a JSON number drops the trailing zero (739.1)."""
    cents = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{cents if cents else Decimal('0.00'):f}"


def shown(text: str) -> str:
    """`text` safe to print on one line: each control, format (bidi included), separator other
    than the space, surrogate, private-use or unassigned character becomes its Python escape, so
    no input (a file name, an -o path) can start a forged FATAL line or reach the terminal raw."""
    return "".join(
        c if c == " " or unicodedata.category(c)[0] not in "CZ" else ascii(c)[1:-1] for c in text
    )


def number(
    obj: dict[str, Any],
    key: str,
    where: str,
    *,
    integer: bool = False,
    required: bool = False,
    cap: int = MAX_COUNT,
) -> Any:
    """A validated non-negative number from obj[key], or None when absent."""
    if key not in obj or obj[key] is None:
        if required:
            raise InputError(f"{where}.{key} is required")
        return None
    v = obj[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise InputError(f"{where}.{key} must be a number")
    if isinstance(v, float) and not math.isfinite(v):  # json.loads accepts NaN and Infinity
        raise InputError(f"{where}.{key} must be a finite number")
    if integer and isinstance(v, float) and not v.is_integer():
        raise InputError(f"{where}.{key} must be a whole number")
    if v < 0 or v > cap:
        raise InputError(f"{where}.{key} must be between 0 and {cap}")
    return int(v) if integer else Decimal(str(v))


def unknown_fields(raw: Any) -> tuple[list[dict[str, Any]], list[str], int]:
    """Every field name of the plan-inputs document `raw` outside the allowed names (each is
    ignored: warn, never exit 2), found before any value is checked: the input_warnings
    entries, their WARN lines and the count of names past MAX_INPUT_WARNINGS (no entry; one WARN
    line counts them). An entry is {field (the path as its WARN line shows it), path (the exact
    segments: keys as strings, list indexes as integers), did_you_mean (the closest allowed name,
    None without one)}. A line shows the name as a JSON string with ASCII escapes, so no control
    or bidi character reaches the terminal; the first line for each object lists its allowed
    names."""
    entries: list[dict[str, Any]] = []
    lines: list[str] = []
    omitted = 0

    def check(obj: Any, allowed: tuple[str, ...], where: str, at: list[str | int]) -> None:
        nonlocal omitted
        if not isinstance(obj, dict):
            return  # its value check reports it
        prefix = f"{where}." if where else ""
        for i, name in enumerate(sorted(str(k) for k in obj if k not in allowed)):
            if len(entries) == MAX_INPUT_WARNINGS:
                omitted += 1
                continue
            near = difflib.get_close_matches(name.lower(), allowed, n=1)
            dym = prefix + near[0] if near else None
            field = prefix + json.dumps(name)
            entries.append({"field": field, "path": [*at, name], "did_you_mean": dym})
            hint = f" (did you mean {dym}?)" if dym else ""
            names = f"; allowed: {', '.join(prefix + a for a in allowed)}" if i == 0 else ""
            lines.append(
                f"WARN: unknown field {field} ignored{hint}{names}; "
                "fix the name and re-run before using the result"
            )

    if isinstance(raw, dict):
        check(raw, INPUT_FIELDS, "", [])
        workload_fields = WORKLOAD_INT_FIELDS + ("current_store_gb",)
        check(raw.get("workload"), workload_fields, "workload", ["workload"])
        sources = raw.get("source_brokers")
        for i, s in enumerate(sources if isinstance(sources, list) else []):
            check(s, SOURCE_FIELDS, f"source_brokers[{i}]", ["source_brokers", i])
        check(raw.get("target"), TARGET_FIELDS, "target", ["target"])
        check(raw.get("secrets_manager"), ("new_secrets",), "secrets_manager", ["secrets_manager"])
    if omitted:
        lines.append(
            f"WARN: {omitted} more unknown field(s) ignored and not listed "
            "(input_warnings_omitted); fix the names and re-run before using the result"
        )
    return entries, lines, omitted


def load_json(path: Path | str, limit: int | None = None) -> Any:
    """Read a JSON file, optionally refusing files larger than `limit` bytes. Its name is
    escaped (shown) in every error, so a name cannot forge a line where the error is printed."""
    name = shown(Path(path).name)
    try:
        with open(path, "rb") as f:
            data = f.read((limit + 1) if limit else -1)
    except OSError as e:
        raise InputError(f"cannot read {name}: {e.strerror}") from e
    if limit and len(data) > limit:
        raise InputError(f"{name} too large (limit {limit} bytes)")
    try:
        return json.loads(data.decode("utf-8"))
    except (
        ValueError,
        RecursionError,
    ) as e:  # JSONDecodeError, UnicodeDecodeError, integers beyond the digit limit, deep nesting
        raise InputError(f"cannot parse {name}: {shown(str(e))}") from e


def usd_dimensions(terms: dict[str, Any], sku: str) -> list[dict[str, Any]]:
    """The on-demand price dimensions of one SKU, each with a validated USD Decimal price."""
    offers = terms.get(sku, {})
    if not isinstance(offers, dict):
        raise InputError(f"price file: terms for {sku} must be an object")
    dims = []
    for term in offers.values():
        pd = term.get("priceDimensions") if isinstance(term, dict) else None
        if not isinstance(pd, dict):
            raise InputError(f"price file: {sku} has no priceDimensions object")
        for d in pd.values():
            ppu = d.get("pricePerUnit") if isinstance(d, dict) else None
            usd = ppu.get("USD") if isinstance(ppu, dict) else None
            if usd is None:
                continue  # not a USD price (for example CNY): no rate
            try:
                price = Decimal(usd) if isinstance(usd, str) else None
            except ArithmeticError:
                price = None
            if price is None or not price.is_finite() or price < 0 or price > 1_000_000:
                raise InputError(f"price file: {sku} has an invalid USD price")
            dims.append({**d, "usd": price})
    return dims


def put(table: dict[str, Any], key: str, value: Decimal) -> None:
    """Record a rate; the same key with a different price makes it ambiguous (no rate)."""
    table[key] = AMBIGUOUS if table.get(key, value) != value else value


def text(obj: dict[str, Any], key: str) -> str:
    """A string attribute, or "" when it is absent or not a string (a list, a number)."""
    v = obj.get(key)
    return v if isinstance(v, str) else ""


def offer_frame(raw: Any, region: str, offer_code: str) -> tuple[str, dict, dict]:
    """Check the shape shared by every AWS Price List v1.0 offer file and that it is for
    offer_code. Returns (publicationDate, products, terms.OnDemand)."""
    if region.startswith("cn-"):
        raise InputError("China Regions publish CNY offer files on another endpoint; not supported")
    if not isinstance(raw, dict):
        raise InputError("price file must be a JSON object (an AWS Price List offer file)")
    if raw.get("offerCode") != offer_code or raw.get("formatVersion") != "v1.0":
        raise InputError(f"price file is not an AWS Price List v1.0 offer file for {offer_code}")
    published = raw.get("publicationDate")
    if not isinstance(published, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T[\d:]+Z$", published):
        raise InputError("price file: publicationDate must look like 2026-09-11T12:44:56Z")
    products, terms = raw.get("products"), raw.get("terms")
    on_demand = terms.get("OnDemand") if isinstance(terms, dict) else None
    if not isinstance(products, dict) or not isinstance(on_demand, dict):
        raise InputError("price file must hold products and terms.OnDemand objects")
    if len(products) > MAX_PRODUCTS:
        raise InputError(f"price file lists more than {MAX_PRODUCTS} products")
    return published, products, on_demand


def offer_result(
    raw: dict, region: str, published: str, url: str, rates: dict[str, Any], in_region: int
) -> dict[str, Any]:
    """The parsed offer: its rates without the ambiguous ones, and where they came from."""
    if not in_region:
        raise InputError(f"price file lists no product for {region}")
    return {
        "region": region,
        "publication_date": published,
        "version": str(raw.get("version", "")),
        "source_url": url.format(region=region),
        "rates": {k: v for k, v in rates.items() if v is not AMBIGUOUS},
    }


def product_attrs(sku: str, p: Any, region: str) -> dict[str, Any]:
    """A product's attributes; a product for another Region rejects the whole file."""
    attrs = p.get("attributes") if isinstance(p, dict) else None
    if not isinstance(attrs, dict):
        raise InputError(f"price file: product {sku} has no attributes object")
    code = text(attrs, "regionCode")
    if code and code != region:
        raise InputError(f"price file is for {code}, but the input region is {region}")
    return attrs


def parse_offer(raw: Any, region: str) -> dict[str, Any]:
    """Validate an AWS Price List offer file for Amazon MQ and return its on-demand USD rates.

    Rates are keyed "RabbitMQ <mode> <instance>", "ActiveMQ <mode> <instance>", "CRDR <instance>",
    "rabbitmq ebs", "activemq ebs", "activemq efs" and "efs free GB-month". A product for another
    Region is refused; a rate listed twice with different prices is dropped. An attribute that is
    not a string is treated as absent, an instance rate below MIN_INSTANCE_RATE as missing, and a
    RabbitMQ Multi-AZ product whose usagetype names a RabbitMQ instance usage other than the
    3-node one ("RabbitMQ-3-InstanceUsage") is no rate. rabbitmq_m7g_listed
    says whether the file lists any RabbitMQ m7g instance (Regions without m7g list none)."""
    published, products, on_demand = offer_frame(raw, region, "AmazonMQ")
    rates: dict[str, Any] = {}
    in_region = 0
    rabbitmq_m7g = False
    for sku, p in products.items():
        attrs = product_attrs(sku, p, region)
        code = text(attrs, "regionCode")
        in_region += code == region
        if not code and not text(attrs, "usagetype").endswith("MQ:StorageUsage"):
            continue  # only the global free storage allowance is priced without a Region
        family, engine = text(p, "productFamily"), text(attrs, "brokerEngine")
        if family not in ("Broker Instances", "Broker Storage"):
            continue  # data transfer and any other family are never priced here
        inst = "mq." + text(attrs, "instanceType").removeprefix("mq.")
        if family == "Broker Instances" and engine == "RabbitMQ" and inst.startswith("mq.m7g."):
            rabbitmq_m7g = True
        dims = usd_dimensions(on_demand, sku)
        flat = [d for d in dims if d.get("beginRange") == "0" and d.get("endRange") == "Inf"]
        if family == "Broker Instances" and engine in OFFER_MODES:
            if len(dims) != 1 or len(flat) != 1 or flat[0].get("unit") != "Hrs":
                continue
            if flat[0]["usd"] < MIN_INSTANCE_RATE:
                continue  # a zero or near-zero instance rate is not a price: no rate
            option = text(attrs, "deploymentOption")
            if text(attrs, "cross-regionDataReplication") == "Yes":
                put(rates, f"CRDR {inst}", flat[0]["usd"])
            elif option in OFFER_MODES[engine]:
                mode = OFFER_MODES[engine][option]
                named = RABBITMQ_USAGE.search(text(attrs, "usagetype"))
                if mode == "CLUSTER_MULTI_AZ" and named and named.group(1) != "3":
                    continue  # not the 3-node cluster rate (for example a per-node SKU): no rate
                put(rates, f"{engine} {mode} {inst}", flat[0]["usd"])
        elif family == "Broker Storage":
            ut = text(attrs, "usagetype")
            usage = next((k for k in OFFER_STORAGE if ut == k or ut.endswith("-" + k)), None)
            if usage and len(dims) == 1 and len(flat) == 1:
                if flat[0].get("unit") == "GB-Mo":
                    put(rates, OFFER_STORAGE[usage], flat[0]["usd"])
            elif ut.endswith("MQ:StorageUsage") and len(dims) == 1 and dims[0]["usd"] == 0:
                try:
                    free = Decimal(str(dims[0].get("endRange")))
                except ArithmeticError:
                    continue
                if free.is_finite() and 0 < free <= 1000:
                    put(rates, "efs free GB-month", free)
    out = offer_result(raw, region, published, OFFER_URL, rates, in_region)
    out["rabbitmq_m7g_listed"] = rabbitmq_m7g
    return out


def parse_secrets_offer(raw: Any, region: str) -> dict[str, Any]:
    """Validate the Region's AWS Price List offer file for AWSSecretsManager and return its
    on-demand USD rate per secret-month (the "Secret" product, unit "Secrets", one flat tier).
    A missing or twice-listed rate with different prices is no rate."""
    published, products, on_demand = offer_frame(raw, region, "AWSSecretsManager")
    rates: dict[str, Any] = {}
    in_region = 0
    for sku, p in products.items():
        attrs = product_attrs(sku, p, region)
        in_region += attrs.get("regionCode", "") == region
        if attrs.get("regionCode") != region or p.get("productFamily") != "Secret":
            continue
        # ap-southeast-1 publishes the same product as APS1-AWSSecretsManager-Secret (singular).
        if not str(attrs.get("usagetype", "")).endswith(
            ("AWSSecretsManager-Secrets", "AWSSecretsManager-Secret")
        ):
            continue
        dims = usd_dimensions(on_demand, sku)
        if (
            len(dims) == 1
            and dims[0].get("beginRange") == "0"
            and dims[0].get("endRange") == "Inf"
            and dims[0].get("unit") == "Secrets"
        ):
            put(rates, SECRET_RATE, dims[0]["usd"])
    return offer_result(raw, region, published, SECRETS_OFFER_URL, rates, in_region)


def secrets_cost(
    region: str, new_secrets: int, offer: dict[str, Any] | None, error: str | None
) -> dict[str, Any]:
    """The Secrets Manager line: new secrets x the secret-month rate, or no figure with the
    pricing page and the inputs."""
    links = {"pricing_page": SECRETS_PRICING_PAGE, "pricing_calculator": PRICING_CALCULATOR}
    api = {
        "estimated": False,
        "note": "API calls are billed per 10,000 requests, separately from the secrets; not "
        "estimated unless the user gives a call rate",
    }
    rate = offer["rates"].get(SECRET_RATE) if offer else None
    if offer is None or rate is None:
        if error:
            why = f"the price file was not used ({error})"
        elif offer:
            why = f"the {region} offer file lists no rate for {SECRET_RATE}"
        else:
            why = "no Secrets Manager price file"
        out = no_figure(
            f"{why}; give no figure and use the Secrets Manager pricing page or the AWS Pricing "
            "Calculator with these inputs",
            {"region": region, "new_secrets": new_secrets},
            [SECRET_RATE] if offer and not error else None,
            SECRETS_PRICING_PAGE,
        )
        out.update({"new_secrets": new_secrets, "api_calls": api})
        if error:
            out["price_file_error"] = error
        return out
    return {
        "computed": True,
        "new_secrets": new_secrets,
        "rate_per_secret_month": float(rate),
        "monthly": money(rate * new_secrets),
        "formula": f"monthly = new secrets x {rate.normalize():f} USD per secret-month; secrets "
        "that already exist cost nothing new",
        "pricing": {
            "region": region,
            "currency": "USD",
            "publication_date": offer["publication_date"],
            "offer_version": offer["version"],
            "source_url": offer["source_url"],
        },
        "links": links,
        "api_calls": api,
    }


def parse_input(raw: Any) -> dict[str, Any]:
    """Validate the plan-inputs document and return a normalised dict."""
    if not isinstance(raw, dict):
        raise InputError("input must be a JSON object")
    region = raw.get("region", "us-east-1")
    if not isinstance(region, str) or not REGION_RE.fullmatch(region):
        raise InputError("region must look like us-east-1")
    mode = raw.get("deployment_mode", "CLUSTER_MULTI_AZ")
    if mode not in TARGET_MODES:
        raise InputError(f"deployment_mode must be one of {TARGET_MODES}")
    allow_test = raw.get("allow_test_instance", False)
    if not isinstance(allow_test, bool):
        raise InputError("allow_test_instance must be true or false")

    wl_raw = raw.get("workload")
    if not isinstance(wl_raw, dict):
        raise InputError("workload is required and must be an object")
    workload: dict[str, Any] = {
        k: number(
            wl_raw,
            k,
            "workload",
            integer=True,
            required=k in REQUIRED_WORKLOAD,
            cap=10_000_000_000 if k == "max_message_bytes" else MAX_COUNT,
        )
        for k in WORKLOAD_INT_FIELDS
    }
    workload["current_store_gb"] = number(wl_raw, "current_store_gb", "workload", cap=MAX_GB)

    src_raw = raw.get("source_brokers", [])
    if not isinstance(src_raw, list):
        raise InputError("source_brokers must be a list")
    sources = []
    for i, s in enumerate(src_raw):
        where = f"source_brokers[{i}]"
        if not isinstance(s, dict):
            raise InputError(f"{where} must be an object")
        inst, smode = s.get("instance"), s.get("deployment_mode")
        if not isinstance(inst, str) or not inst:
            raise InputError(f"{where}.instance is required (for example mq.m5.large)")
        if smode not in SOURCE_MODES:
            raise InputError(f"{where}.deployment_mode must be one of {SOURCE_MODES}")
        stype = s.get("storage_type")
        if stype is not None and stype not in ("efs", "ebs"):
            raise InputError(f"{where}.storage_type must be efs or ebs")
        crdr = s.get("crdr", False)
        if not isinstance(crdr, bool):
            raise InputError(f"{where}.crdr must be true or false")
        if stype == "ebs" and smode != "SINGLE_INSTANCE":
            raise InputError(
                f"{where}: EBS storage exists only on single-instance ActiveMQ brokers; "
                "active/standby brokers use EFS"
            )
        if crdr and not inst.startswith("mq.m5."):
            raise InputError(f"{where}: CRDR is priced for mq.m5 ActiveMQ brokers only")
        if crdr and smode != "ACTIVE_STANDBY_MULTI_AZ":
            raise InputError(f"{where}: CRDR exists only on active/standby ActiveMQ brokers")
        name = s.get("name", f"broker-{i + 1}")
        if not isinstance(name, str) or len(name) > 100:
            raise InputError(f"{where}.name must be a string of at most 100 characters")
        sources.append(
            {
                "name": name,
                "instance": inst,
                "deployment_mode": smode,
                "storage_type": stype,
                "storage_gb": number(s, "storage_gb", where, cap=MAX_GB),
                "crdr": crdr,
            }
        )

    t_raw = raw.get("target") or {}
    if not isinstance(t_raw, dict):
        raise InputError("target must be an object")
    t_inst = t_raw.get("instance")
    if t_inst is not None and not isinstance(t_inst, str):
        raise InputError("target.instance must be a string")
    count = number(t_raw, "broker_count", "target", integer=True, cap=1000)
    if count == 0:
        raise InputError("target.broker_count must be >= 1")
    storage = number(t_raw, "storage_gb_per_node", "target", integer=True, cap=MAX_GB)
    sm_raw, new_secrets = raw.get("secrets_manager"), None
    if sm_raw is not None:
        if not isinstance(sm_raw, dict):
            raise InputError("secrets_manager must be an object")
        new_secrets = number(
            sm_raw, "new_secrets", "secrets_manager", integer=True, required=True, cap=MAX_SECRETS
        )
    return {
        "new_secrets": new_secrets,
        "region": region,
        "mode": mode,
        "allow_test": allow_test,
        "workload": workload,
        "sources": sources,
        "target": {"instance": t_inst, "broker_count": count or 1, "storage_gb_per_node": storage},
    }


def with_builtin_exchanges(workload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """The workload as sized, with RabbitMQ's built-in exchanges added to the application
    exchanges, and the assumption that says so (None when no exchange count is given)."""
    apps = workload.get("exchanges")
    if apps is None:
        return workload, None
    vhosts = max(workload.get("vhosts") or 1, 1)
    total = apps + BUILTIN_EXCHANGES_PER_VHOST * vhosts
    note = (
        f"exchanges is compared with cluster_exchange_limit as {apps} application exchanges plus "
        f"RabbitMQ's {BUILTIN_EXCHANGES_PER_VHOST} built-in exchanges per vhost (the default "
        "exchange, amq.direct, amq.fanout, amq.headers, amq.match, amq.topic and "
        f"amq.rabbitmq.trace) x {vhosts} vhost(s) = {total}"
    )
    return {**workload, "exchanges": total}, note


def fits(
    limits: dict[str, int], workload: dict[str, Any], nodes: int, kind: str = "default"
) -> tuple[bool, list[str]]:
    """Return (ok, failures). Per-node fields assume an even spread across nodes."""
    failures = []
    for k in SIZING_FIELDS:
        need = workload.get(k)
        if need is None:
            continue
        per = math.ceil(need / nodes) if k in PER_NODE_FIELDS else need
        if per > limits[k]:
            failures.append(
                f"{k}: need {per}{' per node' if k in PER_NODE_FIELDS else ''}, {kind} limit {limits[k]}"
            )
    return (not failures), failures


def disk_headroom(db: dict[str, Any], mode: str) -> Decimal:
    """The disk alarm's free-space headroom in GB, rounded once to 0.01 GB."""
    return (Decimal(db["disk_alarm_free_gib"][mode]) * GIB_IN_GB).quantize(Decimal("0.01"))


def storage_margin(
    db: dict[str, Any], mode: str, inst: str, need: Decimal, disk_gb: int
) -> dict[str, Any]:
    """The free disk per node above the disk alarm limit at the peak store and, when the disk
    leaves less than STORAGE_MARGIN_GB, a warning: on a cluster with a StorageSize step that fits,
    recommend that step (costed by a re-run) with the sized disk as the cheaper option; otherwise
    keep the sized disk and name the larger instance, smaller backlog or cluster to offer."""
    margin = Decimal(disk_gb) - need
    out: dict[str, Any] = {
        "margin_above_alarm_gb": float(margin),
        "margin_disk_gb_per_node": disk_gb,
    }
    if margin >= STORAGE_MARGIN_GB:
        return out
    disk = db["disk_gb_per_node"][mode][inst]
    step = db["storage_step_gb"]
    better = int(math.ceil((need + STORAGE_MARGIN_GB) / step) * step)
    keep = (
        f"keep StorageSize {disk_gb} as sized"
        if mode == "CLUSTER_MULTI_AZ" and disk_gb != disk["default"]
        else f"keep the default {disk_gb} GB disk as sized"
    )
    lead = (
        f"{disk_gb} GB per node leaves {margin} GB free above the disk alarm limit at the peak "
        f"store, under the {STORAGE_MARGIN_GB} GB the configurable storage best practice "
        f"({STORAGE_PRACTICE}) treats as no action needed; "
    )
    head = lead + f"{keep}; "
    if mode == "CLUSTER_MULTI_AZ" and better <= disk["max"]:
        out["storage_size_for_margin_gb"] = better
        out["margin_warning"] = lead + (
            f"recommend StorageSize {better} (cost it with target.storage_gb_per_node) and name "
            + (
                f"StorageSize {disk_gb}"
                if disk_gb != disk["default"]
                else f"the default {disk_gb} GB disk"
            )
            + " as the cheaper option"
        )
    elif mode != "CLUSTER_MULTI_AZ":
        out["storage_size_for_margin_gb"] = None
        out["margin_warning"] = head + (
            f"the single-instance disk is fixed at {disk['max']} GB, so offer a smaller backlog "
            "or a cluster sized for it as an option"
        )
    else:
        order = db["instance_order"]
        disks = db["disk_gb_per_node"][mode]
        larger = next(
            (
                i
                for i in order[order.index(inst) + 1 :]
                if disks[i]["max"] >= need + STORAGE_MARGIN_GB
            ),
            None,
        )
        out["storage_size_for_margin_gb"] = None
        out["margin_warning"] = head + (
            f"no StorageSize up to the {disk['max']} GB maximum of {inst} leaves that much, so "
            + (
                f"offer {larger} (up to {disks[larger]['max']} GB per node) as an option"
                if larger
                else "offer a smaller backlog or splitting it across brokers as an option"
            )
        )
    return out


def storage_check(
    db: dict[str, Any], mode: str, order: list[str], recommended: str, store: Decimal | None
) -> tuple[dict[str, Any], str | None]:
    """Check the current store against disk per node. Returns (report, instance or None if too big)."""
    if store is None:
        return {"checked": False, "reason": "workload.current_store_gb not given"}, recommended
    headroom = disk_headroom(db, mode)
    need = store + headroom
    disks = db["disk_gb_per_node"][mode]
    chosen = next((i for i in order[order.index(recommended) :] if disks[i]["max"] >= need), None)
    report: dict[str, Any] = {
        "checked": True,
        "current_store_gb": float(store),
        "headroom_gb": float(headroom),
        "need_gb_per_node": float(need),
        "note": "quorum queues keep a copy of every message on each node, so the whole store is "
        "compared with the disk of one node",
    }
    if chosen is None:
        largest = disks[order[-1]]["max"]
        report.update({"fits": False, "largest_disk_per_node_gb": largest})
        return report, None
    disk = disks[chosen]
    size_gb = None
    if disk["default"] < need:
        step = db["storage_step_gb"]
        size_gb = int(math.ceil(need / step) * step)
    report.update(
        {
            "fits": True,
            "instance": chosen,
            "per_node_disk_default_gb": disk["default"],
            "per_node_disk_max_gb": disk["max"],
            "fits_default": size_gb is None,
            "storage_size_gb": size_gb,
            "drove_instance_choice": chosen != recommended,
            **storage_margin(db, mode, chosen, need, size_gb or disk["default"]),
        }
    )
    return report, chosen


def flat_limit_check(
    db: dict[str, Any], mode: str, inst: str, key: str, need: int | None
) -> dict[str, Any]:
    """Whether a limit that is the same on every instance size must be raised (it never sizes the
    broker); FLAT_LIMITS gives its wording and output key suffix."""
    _, name, beyond, unit = FLAT_LIMITS[key]
    default, maximum = db["default"][mode][inst][key], db["maximum"][mode][inst][key]
    if need is None:
        return {"checked": False}
    if need <= default:
        return {"checked": True, "action": "none", f"default_limit{unit}": default}
    if need <= maximum:
        return {
            "checked": True,
            "action": f"raise the {name} resource limit to at least this value",
            f"required{unit}": need,
            f"default_limit{unit}": default,
            f"maximum_limit{unit}": maximum,
        }
    return {
        "checked": True,
        "action": f"not supported: {beyond}",
        f"required{unit}": need,
        f"maximum_limit{unit}": maximum,
    }


def node_failure_check(
    db: dict[str, Any], mode: str, inst: str, workload: dict[str, Any], nodes: int, kind: str
) -> dict[str, Any]:
    """Connections and channels per node with one cluster node down, against inst's `kind`
    ("maximum" or "default") limits."""
    if nodes < 2:
        return {"checked": False}
    limits = db[kind][mode]
    down = {  # never empty: connections is required
        k: math.ceil(workload[k] / (nodes - 1))
        for k in PER_NODE_FIELDS
        if workload.get(k) is not None
    }
    exceeded = [
        f"{k}: need {v} per node with one node down, {kind} limit {limits[inst][k]}"
        for k, v in down.items()
        if v > limits[inst][k]
    ]
    order = db["instance_order"]
    next_fit = next(
        (i for i in order[order.index(inst) :] if all(v <= limits[i][k] for k, v in down.items())),
        None,
    )
    report: dict[str, Any] = {"checked": True, "instance": inst, "limits_checked": kind}
    for k, v in down.items():
        report[f"{k}_per_node_if_one_node_down"] = v
        report[f"{k}_{kind}_limit"] = limits[inst][k]
    report.update(
        {
            "fits": not exceeded,
            "limits_exceeded": exceeded,
            "next_size_that_fits": next_fit if exceeded else None,
            "not_checked": [k for k in PER_NODE_FIELDS if k not in down],
            "note": "when a node restarts, its clients reconnect to the other nodes, so their "
            "connections and channels must fit on the nodes that stay up",
        }
    )
    return report


def limits_to_raise(
    db: dict[str, Any], mode: str, inst: str, workload: dict[str, Any], nodes: int
) -> list[dict[str, Any]]:
    """Every resource limit of inst whose default is below the need and whose maximum holds it:
    the configuration key and the value to set. Connections and channels are per node, counted
    with one node down on a cluster (ceil(need / 2) on 3 nodes); the others are per broker, per
    channel or per message. A need above the maximum is not listed: no configuration can hold it
    (message_size and consumers_per_channel say what to do instead)."""
    out = []
    for k in WORKLOAD_INT_FIELDS:
        need = workload.get(k)
        if need is None:
            continue
        if k in PER_NODE_FIELDS:
            need = math.ceil(need / (nodes - 1)) if nodes > 1 else need
        default, maximum = db["default"][mode][inst][k], db["maximum"][mode][inst][k]
        if default < need <= maximum:
            out.append(
                {
                    "resource": k,
                    "config_key": CONFIG_KEYS[k],
                    "raise_to": need,
                    "default_limit": default,
                    "maximum_limit": maximum,
                    "per": "node" if k in PER_NODE_FIELDS else LIMIT_SCOPE.get(k, "broker"),
                }
            )
    return out


def raise_reason(x: dict[str, Any], nodes: int) -> str:
    """One limits_to_raise entry as a reason: the need, its default, and the value to set."""
    scope = f" per {x['per']}" + (" with one node down" if x["per"] == "node" and nodes > 1 else "")
    return (
        f"{x['resource']}: need {x['raise_to']}{scope}, default limit {x['default_limit']}; "
        f"raise {x['config_key']} to {x['raise_to']} (maximum {x['maximum_limit']})"
    )


def storage_reason(storage: dict[str, Any]) -> str | None:
    """A storage_check report as a reason when its size needs a StorageSize above the default."""
    if not storage.get("fits") or storage["storage_size_gb"] is None:
        return None
    return (
        f"storage: need {storage['need_gb_per_node']} GB per node, default "
        f"{storage['per_node_disk_default_gb']} GB; set StorageSize to "
        f"{storage['storage_size_gb']} GB (maximum {storage['per_node_disk_max_gb']} GB)"
    )


def pick(
    db: dict[str, Any],
    mode: str,
    order: list[str],
    workload: dict[str, Any],
    nodes: int,
    kind: str,
) -> dict[str, Any]:
    """The smallest size in order whose `kind` limits hold the workload, whose disk holds the
    store, and whose `kind` limits hold connections and channels with one node down. instance
    is None when no size does."""
    reasons: dict[str, list[str]] = {}
    base = None
    for inst in order:
        ok, fail = fits(db[kind][mode][inst], workload, nodes, kind)
        reasons[inst] = fail
        if ok:
            base = inst
            break
    out: dict[str, Any] = {"instance": None, "reasons": reasons}
    if base is None:
        return out
    start: str | None = base
    while start is not None:
        # The disk check from `start`: its report (fits, drove_instance_choice) is for the size
        # it picks from there, which may be larger than `start` or none at all.
        storage, chosen = storage_check(db, mode, order, start, workload.get("current_store_gb"))
        out["storage"] = storage
        # Every size the disk or the one-node-down check skips gets its own reason, not only the
        # first.
        for inst in order[order.index(start) : order.index(chosen) if chosen else len(order)]:
            reasons[inst] = [
                f"disk: need {storage['need_gb_per_node']} GB per node, "
                f"max {db['disk_gb_per_node'][mode][inst]['max']}"
            ]
        if chosen is None:
            return out
        head = node_failure_check(db, mode, chosen, workload, nodes, kind)
        out["node_failure_headroom"] = head
        if not head["checked"] or head["fits"]:
            out["instance"] = chosen
            return out
        start = head["next_size_that_fits"]
        for inst in order[order.index(chosen) : order.index(start) if start else len(order)]:
            reasons[inst] = node_failure_check(db, mode, inst, workload, nodes, kind)[
                "limits_exceeded"
            ]
    return out


def costed_headroom(
    db: dict[str, Any], mode: str, inst: str, workload: dict[str, Any], nodes: int
) -> dict[str, Any]:
    """node_failure_headroom for the costed instance against the limits it runs with: its
    default, or, for connections or channels in its limits_to_raise, the raise_to set in its
    configuration (limits_checked "configured", {field}_configured_limit). The maximum is only
    the ceiling a raise may reach, so it is never the limit checked here: a raise to exactly the
    need leaves no spare with one node down. Without such a raise it is the default-limit check
    (at or above the upper bound, the upper bound's own)."""
    head = node_failure_check(db, mode, inst, workload, nodes, "default")
    raised = {
        x["resource"]: x["raise_to"]
        for x in limits_to_raise(db, mode, inst, workload, nodes)
        if x["resource"] in PER_NODE_FIELDS
    }
    if not head["checked"] or not raised:
        return head
    defaults = db["default"][mode][inst]
    down = {
        k: head[f"{k}_per_node_if_one_node_down"]
        for k in PER_NODE_FIELDS
        if f"{k}_per_node_if_one_node_down" in head
    }
    limit = {k: raised.get(k, defaults[k]) for k in down}
    exceeded = [
        f"{k}: need {v} per node with one node down, configured limit {limit[k]}"
        for k, v in down.items()
        if v > limit[k]
    ]
    report: dict[str, Any] = {"checked": True, "instance": inst, "limits_checked": "configured"}
    for k, v in down.items():
        report[f"{k}_per_node_if_one_node_down"] = v
        report[f"{k}_configured_limit"] = limit[k]
    report.update(
        {
            "fits": not exceeded,
            "limits_exceeded": exceeded,
            "next_size_that_fits": None,
            "not_checked": head["not_checked"],
            "note": head["note"]
            + "; the configured limit is the raise_to of limits_to_raise, else the default",
        }
    )
    return report


def size(
    db: dict[str, Any], mode: str, allow_test: bool, workload: dict[str, Any]
) -> dict[str, Any]:
    """The sizing range: the upper bound from the default limits, the lower bound from the maximum
    limits, both with one cluster node down. The recommendation is the upper bound, or the
    largest size when no size holds the workload on its defaults."""
    nodes = db["cluster_nodes"] if mode == "CLUSTER_MULTI_AZ" else 1
    order = list(db["instance_order"])
    if not allow_test:
        order = order[order.index(db["production_floor"]) :]

    upper = pick(db, mode, order, workload, nodes, "default")
    lower = pick(db, mode, order, workload, nodes, "maximum")
    # No size holds the workload on its defaults: recommend the largest size with its limits
    # raised, never the lower bound, which gave a smaller size for more load (32,000
    # connections gave mq.m7g.16xlarge, 32,001 gave mq.m7g.2xlarge).
    rec = upper["instance"] or (order[-1] if lower["instance"] else None)
    ruling = upper if rec else lower
    result: dict[str, Any] = {
        "deployment_mode": mode,
        "nodes": nodes,
        "recommended_instance": rec,
        "skipped_test_only_instance": not allow_test,
        "not_checked": sorted(k for k in SIZING_FIELDS if workload.get(k) is None),
        **{
            out_key: flat_limit_check(db, mode, order[0], k, workload.get(k))
            for k, (out_key, *_) in FLAT_LIMITS.items()
        },
        "why_smaller_instances_do_not_fit": {
            k: v for k, v in ruling["reasons"].items() if v and k != rec
        },
        "limits_source": {
            "engine": db["engine"],
            "verified": db["verified"],
            "disk_verified": db["disk_verified"],
            "urls": db["source"],
            "field_urls": db["field_sources"],
        },
        "assumptions": [
            (
                "connections and channels are spread evenly across cluster nodes, and both "
                "bounds hold them with one node down: ceil(need / 2) per node on the 2 nodes "
                "that stay up"
                if nodes > 1
                else "a single node holds all connections and channels"
            ),
            "throughput is not part of this sizing; load-test the target at the peak message rate before cutover",
        ],
    }
    if "storage" in ruling:
        result["storage"] = ruling["storage"]
    if rec is None:
        return result
    if not upper["instance"]:  # the disk report is for the recommendation, not either bound
        result["storage"], _ = storage_check(db, mode, order, rec, workload.get("current_store_gb"))

    def bound(p: dict[str, Any], kind: str) -> dict[str, Any]:
        inst = p["instance"]
        out = {"instance": inst, "limits": kind}
        if inst is not None:
            out["node_failure_headroom"] = p["node_failure_headroom"]
            out["storage"] = p["storage"]
            out["limits_to_raise"] = limits_to_raise(db, mode, inst, workload, nodes)
        return out

    upper_bound = bound(upper, "default")
    upper_raises = ", ".join(x["config_key"] for x in upper_bound.get("limits_to_raise", []))
    result["range"] = {
        "upper_bound": upper_bound,
        "lower_bound": bound(lower, "maximum"),
        "note": (
            (
                "upper_bound holds the workload on its default sizing limits; set its "
                f"limits_to_raise ({upper_raises}, the same on every size) in the broker "
                "configuration"
                if upper_raises
                else "upper_bound holds the workload on the default resource limits, which the "
                "broker runs with out of the box"
            )
            + "; lower_bound holds it on the maximum limits, which "
            "Amazon MQ for RabbitMQ supports once its limits_to_raise are set in the broker "
            "configuration. Stay at upper_bound until a load test of the workload validates a "
            "smaller size."
            if upper["instance"]
            else "no size holds the workload on the default resource limits; the "
            f"recommendation is the largest size, {rec}, with its limits_to_raise set in the "
            "broker configuration; lower_bound is the smallest size that holds it once its "
            "limits_to_raise are set, for after a load test of the workload validates it"
        ),
    }
    result["why_smaller_than_lower_bound"] = {
        k: v for k, v in lower["reasons"].items() if v and k != lower["instance"]
    }
    # Each size from the lower bound up to the recommendation, the sizes a load test can validate,
    # with every limit its load test needs raised: that size's limits_to_raise (connections and
    # channels with one node down on a cluster), and the StorageSize its test broker needs when
    # its default disk does not hold the store. Both are what a re-run with target.instance (only)
    # set to that size gives in sizing.limits_to_raise and sizing.storage: as data in
    # smaller_sizes_to_validate, with the 10 GB margin step, and as text lines in
    # why_smaller_sizes_need_raised_limits.
    low = lower["instance"] or rec
    result["smaller_sizes_to_validate"] = []
    result["why_smaller_sizes_need_raised_limits"] = {}
    for k in order[order.index(low) : order.index(rec)]:
        raised = limits_to_raise(db, mode, k, workload, nodes)
        disk = storage_check(db, mode, order, k, workload.get("current_store_gb"))[0]
        entry: dict[str, Any] = {
            "instance": k,
            "limits_to_raise": raised,
            "storage_size_gb": None,
            "storage_size_for_margin_gb": None,
        }
        if disk.get("fits"):
            # The margin a re-run with only target.instance set to k gives in sizing.storage:
            # run_parsed() computes it from need_gb_per_node on the disk it bills (the
            # StorageSize, else the default), so the same is done here.
            gb = disk["storage_size_gb"] or disk["per_node_disk_default_gb"]
            margin = storage_margin(db, mode, k, Decimal(str(disk["need_gb_per_node"])), gb)
            entry["storage_size_gb"] = disk["storage_size_gb"]
            entry["storage_size_for_margin_gb"] = margin.get("storage_size_for_margin_gb")
            if "margin_warning" in margin:
                entry["margin_warning"] = margin["margin_warning"]
        result["smaller_sizes_to_validate"].append(entry)
        line = storage_reason(disk)
        result["why_smaller_sizes_need_raised_limits"][k] = [
            raise_reason(x, nodes) for x in raised
        ] + ([line] if line else [])
    result["limits_to_raise"] = limits_to_raise(db, mode, rec, workload, nodes)
    result["load_test_before_cutover"] = bool(result["limits_to_raise"])
    # The recommendation's own headroom; with no default fit it is not either bound's.
    result["node_failure_headroom"] = costed_headroom(db, mode, rec, workload, nodes)
    return result


def requested_storage_size(db: dict[str, Any], mode: str, inst: str, gb: int) -> int | None:
    """The StorageSize to set for a requested disk: none on a single instance (its disk is fixed)
    or when the request is the instance's default disk."""
    default = db["disk_gb_per_node"][mode][inst]["default"]
    return gb if mode == "CLUSTER_MULTI_AZ" and gb != default else None


def target_storage(
    db: dict[str, Any], mode: str, inst: str, requested: int | None, sizing: dict[str, Any]
) -> int:
    """GB per node to bill: the requested StorageSize, else the default or the smallest StorageSize that
    holds the current store. Whichever it is, it must hold the store the sizing checked."""
    disk = db["disk_gb_per_node"][mode][inst]
    st = sizing.get("storage") or {}
    need = Decimal(str(st["need_gb_per_node"])) if st.get("checked") else None
    if need is not None and disk["max"] < need:
        raise InputError(
            f"the current store needs {need} GB per node; {inst} holds at most {disk['max']} GB"
        )
    if mode == "SINGLE_INSTANCE":
        if requested is not None and requested != disk["default"]:
            raise InputError(
                f"single-instance brokers have a fixed {disk['default']} GB disk; "
                "omit target.storage_gb_per_node"
            )
        return disk["default"]
    if requested is not None and need is not None and requested < need:
        raise InputError(
            f"target.storage_gb_per_node {requested} GB is below the {need} GB per node the "
            "current store needs (store plus disk alarm headroom)"
        )
    if requested is not None:
        if requested % db["storage_step_gb"]:
            raise InputError(
                f"target.storage_gb_per_node must be a multiple of {db['storage_step_gb']} GB"
            )
        if requested < disk["default"]:
            raise InputError(
                f"target.storage_gb_per_node must be at least the {disk['default']} GB "
                f"default for {inst}"
            )
        if requested > disk["max"]:
            raise InputError(
                f"target.storage_gb_per_node exceeds the {disk['max']} GB maximum for {inst}"
            )
        return requested
    if need is None or disk["default"] >= need:
        return int(disk["default"])
    step = db["storage_step_gb"]
    return int(math.ceil(need / step) * step)


def calculator_inputs(
    region: str, mode: str, inst: str, count: int, gb_per_node: int, cluster_nodes: int
) -> dict[str, Any]:
    """The exact inputs to enter on the pricing page or in the AWS Pricing Calculator."""
    return {
        "region": region,
        "instance": inst,
        "deployment_mode": mode,
        "nodes": cluster_nodes if mode == "CLUSTER_MULTI_AZ" else 1,
        "broker_count": count,
        "storage_gb_per_node": gb_per_node,
        "hours_per_month": HOURS_PER_MONTH,
    }


def no_figure(
    reason: str,
    inputs: dict[str, Any],
    missing: list[str] | None = None,
    page: str = PRICING_PAGE,
) -> dict:
    """The cost block when no figure can be given: why, the links, and the exact inputs."""
    out: dict[str, Any] = {
        "computed": False,
        "reason": reason,
        "links": {"pricing_page": page, "pricing_calculator": PRICING_CALCULATOR},
        "calculator_inputs": inputs,
    }
    if missing:
        out["missing_rates"] = missing
    return out


def source_cost(
    rates: dict[str, Decimal], hours: Decimal, sources: list[dict[str, Any]]
) -> tuple[dict[str, Any], Decimal | None, list[str]]:
    """Source broker lines from the offer file. Returns (block, total or None, notes)."""
    lines, notes, missing = [], [], []
    src_total = Decimal(0)
    efs_free = rates.get("efs free GB-month")
    for s in sources:
        inst_rate = rates.get(f"ActiveMQ {s['deployment_mode']} {s['instance']}")
        if inst_rate is None:
            missing.append(f"ActiveMQ {s['deployment_mode']} {s['instance']}")
        storage_rate = None
        if s["storage_gb"] is not None and s["storage_type"]:
            storage_rate = rates.get(f"activemq {s['storage_type']}")
            if storage_rate is None:
                missing.append(f"ActiveMQ {s['storage_type']} storage")
        else:
            notes.append(
                f"source {s['name']}: storage not included (give storage_type and storage_gb)"
            )
        crdr_rate = rates.get(f"CRDR {s['instance']}") if s["crdr"] else Decimal(0)
        if crdr_rate is None:
            missing.append(f"CRDR {s['instance']}")
        if missing or inst_rate is None or crdr_rate is None:  # every missing rate is listed
            continue
        inst_cost = inst_rate * hours
        storage_cost = None
        if storage_rate is not None:
            billable = s["storage_gb"]
            if s["storage_type"] == "efs":
                billable -= min(efs_free or Decimal(0), billable)
            storage_cost = billable * storage_rate
        crdr_cost = crdr_rate * hours
        total = inst_cost + (storage_cost or 0) + crdr_cost
        src_total += total
        lines.append(
            {
                "name": s["name"],
                "instance": s["instance"],
                "deployment_mode": s["deployment_mode"],
                "instance_monthly": money(inst_cost),
                "storage_monthly": money(storage_cost) if storage_cost is not None else None,
                "crdr_monthly": money(crdr_cost) if s["crdr"] else None,
                "total_monthly": money(total),
            }
        )
    if missing:
        missing = list(dict.fromkeys(missing))  # one entry per rate, in order
        notes.append(
            "no source cost: the offer file lists no rate for "
            + ", ".join(missing)
            + "; check the pricing page"
        )
        return (
            {"computed": False, "brokers": [], "total_monthly": None, "missing_rates": missing},
            None,
            notes,
        )
    if any(s["storage_type"] == "efs" and s["storage_gb"] for s in sources) and efs_free is None:
        notes.append("the offer file lists no free EFS allowance, so none is applied")
    if any(s["crdr"] for s in sources):
        notes.append(
            "CRDR is billed on both the primary and the replica broker; list each as its own source"
        )
    block = {
        "computed": True,
        "brokers": lines,
        "total_monthly": money(src_total) if sources else None,
    }
    return block, (src_total if sources else None), notes


def cost(
    offer: dict[str, Any],
    sources: list[dict[str, Any]],
    mode: str,
    inst: str,
    count: int,
    gb_per_node: int,
    cluster_nodes: int = 3,
) -> dict[str, Any]:
    """Monthly USD list-price cost of the sources and the target, from the parsed offer file."""
    rates, hours = offer["rates"], Decimal(HOURS_PER_MONTH)
    inputs = calculator_inputs(offer["region"], mode, inst, count, gb_per_node, cluster_nodes)
    rate, ebs = rates.get(f"RabbitMQ {mode} {inst}"), rates.get("rabbitmq ebs")
    missing = [
        k
        for k, v in ((f"RabbitMQ {mode} {inst}", rate), ("RabbitMQ ebs storage", ebs))
        if v is None
    ]
    if missing and not offer.get("rabbitmq_m7g_listed", True):
        out = no_figure(
            f"the {offer['region']} offer file lists no RabbitMQ m7g instance: Amazon MQ for "
            f"RabbitMQ on m7g (which RabbitMQ 4 needs) is not offered in {offer['region']}, so "
            "this broker cannot be created there; give no figure, do not pass Gate 1 with this "
            "Region, and ask the user to choose a Region that offers it (check the pricing page)",
            inputs,
            missing,
        )
        out["m7g_offered_in_region"] = False
        return out
    if missing:
        return no_figure(
            f"the {offer['region']} offer file lists no rate for {', '.join(missing)}; "
            "give no figure and use the pricing page or the AWS Pricing Calculator",
            inputs,
            missing,
        )
    src_block, src_total, notes = source_cost(rates, hours, sources)
    nodes = inputs["nodes"]
    t_inst_cost = rate * hours * count
    t_storage = Decimal(gb_per_node) * nodes * count * ebs
    t_total = t_inst_cost + t_storage
    per_broker = (
        f"{rate.normalize():f} USD per broker-hour x {HOURS_PER_MONTH} h "
        + (
            f"(the cluster rate covers all {nodes} nodes)"
            if nodes > 1
            else "(single-instance rate)"
        )
        + f" + {nodes} node{'s' if nodes > 1 else ''} x {gb_per_node} GB per node x "
        f"{ebs.normalize():f} USD per GB-month (storage is billed per node)"
    )
    result: dict[str, Any] = {
        "computed": True,
        "formula": "monthly = "
        + (f"{count} brokers x ({per_broker})" if count > 1 else per_broker),
        "pricing": {
            "region": offer["region"],
            "currency": "USD",
            "publication_date": offer["publication_date"],
            "offer_version": offer["version"],
            "source_url": offer["source_url"],
            "hours_per_month": HOURS_PER_MONTH,
            "basis": "USD list price (on-demand) from the AWS Price List offer file; the free EFS "
            "allowance is applied per source broker; excludes data transfer, private networking "
            "(USD 0.01 per GB processed plus the VPC Lattice resource gateway charge), public IPv4 "
            "address charges, free tier credits, taxes, discounts and credits",
        },
        "links": {"pricing_page": PRICING_PAGE, "pricing_calculator": PRICING_CALCULATOR},
        "source": src_block,
        "target": {
            "instance": inst,
            "deployment_mode": mode,
            "broker_count": count,
            "nodes": nodes,
            "hourly_rate": float(rate),
            "storage_gb_per_node": gb_per_node,
            "instance_monthly": money(t_inst_cost),
            "storage_monthly": money(t_storage),
            "total_monthly": money(t_total),
        },
        "notes": notes,
    }
    if src_total is not None:
        delta = t_total - src_total
        result["change"] = {
            "monthly": money(delta),
            "percent": money(delta / src_total * 100) if src_total else None,
        }
    if sources and len(sources) > 1 and count < len(sources):
        result["consolidation"] = (
            f"{count} RabbitMQ broker(s) replace {len(sources)} ActiveMQ brokers; this holds "
            "only if the workload sums the traffic of every source broker"
        )
    return result


def run(
    raw: Any,
    prices: Any = None,
    price_error: str | None = None,
    secrets_prices: Any = None,
    secrets_error: str | None = None,
    warn: Callable[[str], None] = lambda line: None,
) -> tuple[int, dict[str, Any]]:
    """Validate, size and cost. `prices` is the loaded offer file, or None for no figure;
    `price_error` says why a given price file could not be read. A price file that cannot be used
    leaves the sizing intact and gives no figure. `secrets_prices` and `secrets_error` do the same
    for the AWSSecretsManager offer file. Unknown field names are ignored and listed in the
    output's input_warnings, past MAX_INPUT_WARNINGS counted in input_warnings_omitted (on an
    InputError, in its attributes of those names); each WARN line goes to `warn` before any value
    is checked. Returns (exit code, output document)."""
    warnings, lines, omitted = unknown_fields(raw)
    for line in lines:
        warn(line)
    try:
        code, out = run_parsed(parse_input(raw), prices, price_error, secrets_prices, secrets_error)
    except InputError as e:
        e.input_warnings, e.input_warnings_omitted = warnings, omitted
        raise
    if warnings:
        out["input_warnings"] = warnings
    if omitted:
        out["input_warnings_omitted"] = omitted
    return code, out


def run_parsed(
    inp: dict[str, Any],
    prices: Any,
    price_error: str | None,
    secrets_prices: Any,
    secrets_error: str | None,
) -> tuple[int, dict[str, Any]]:
    """run() on the parsed input `inp`."""
    offer = None
    if prices is not None and price_error is None:
        try:
            offer = parse_offer(prices, inp["region"])
        except InputError as e:
            price_error = str(e)
    db = load_json(LIMITS_FILE)
    mode = inp["mode"]
    workload, exchange_note = with_builtin_exchanges(inp["workload"])
    sizing = size(db, mode, inp["allow_test"], workload)
    if exchange_note:
        sizing["assumptions"].append(exchange_note)
    if sizing["recommended_instance"] is None:
        down = " (connections and channels counted with one node down)"
        down = down if sizing["nodes"] > 1 else ""
        why = (
            "the message store does not fit the disk of the largest instance; reduce the backlog or split it "
            "across brokers"
            if sizing.get("storage", {}).get("fits") is False
            else f"the workload exceeds the maximum limits of the largest m7g instance{down}; split "
            "it across brokers or review the inputs"
        )
        return 3, {"sizing": sizing, "error": why}
    t = inp["target"]
    inst = t["instance"] or sizing["recommended_instance"]
    if inst not in db["instance_order"]:
        raise InputError(f"target.instance must be one of {db['instance_order']}")
    if t["broker_count"] > 1:
        sizing["assumptions"].append(
            "each broker is sized for the whole workload given; with several "
            "brokers, give the workload per broker"
        )
    if t["instance"]:
        order = db["instance_order"]
        if order.index(inst) < order.index(db["production_floor"]) and not inp["allow_test"]:
            raise InputError(
                f"{inst} is recommended for testing only; set allow_test_instance for a test broker"
            )
        rec = sizing["recommended_instance"]
        low = sizing["range"]["lower_bound"]["instance"] or rec
        if order.index(inst) < order.index(low):
            return 4, {
                "sizing": sizing,
                "error": f"the requested {inst} does not hold the workload even with its limits "
                f"raised (see why_smaller_than_lower_bound); the smallest that does is {low}",
            }
        if inst != rec:
            storage, _ = storage_check(db, mode, order, inst, workload.get("current_store_gb"))
            if storage.get("fits"):
                storage["drove_instance_choice"] = sizing["storage"]["drove_instance_choice"]
            sizing["storage"] = storage
            sizing["limits_to_raise"] = limits_to_raise(db, mode, inst, workload, sizing["nodes"])
            sizing["load_test_before_cutover"] = bool(sizing["limits_to_raise"])
            sizing["node_failure_headroom"] = costed_headroom(
                db, mode, inst, workload, sizing["nodes"]
            )
    gb = target_storage(db, mode, inst, t["storage_gb_per_node"], sizing)
    st = sizing.get("storage") or {}
    if st.get("fits"):  # the margin of the disk actually costed (a requested StorageSize)
        st = {
            k: v for k, v in st.items() if k not in ("margin_warning", "storage_size_for_margin_gb")
        }
        st.update(storage_margin(db, mode, inst, Decimal(str(st["need_gb_per_node"])), gb))
        if t["storage_gb_per_node"] is not None:  # create-broker.json gets the disk costed
            disk_size = requested_storage_size(db, mode, inst, gb)
            if st.get("storage_size_gb") != disk_size:
                st["sized_storage_size_gb"] = st.get("storage_size_gb")
            st["storage_size_gb"], st["fits_default"] = disk_size, disk_size is None
        sizing["storage"] = st  # a copy: range.*.storage keep their own disk's margin
    elif t["storage_gb_per_node"] is not None:  # no store figure: still name the disk to set
        disk_size = requested_storage_size(db, mode, inst, gb)
        sizing["storage"] = {**st, "storage_size_gb": disk_size, "requested_gb_per_node": gb}
    if offer is None:
        why = f"the price file was not used ({price_error})" if price_error else "no price file"
        c: dict[str, Any] = no_figure(
            f"{why}; give no figure and use the pricing page or the AWS Pricing "
            f"Calculator for {inp['region']} with these inputs",
            calculator_inputs(
                inp["region"], mode, inst, t["broker_count"], gb, db["cluster_nodes"]
            ),
        )
        if price_error:
            c["price_file_error"] = price_error
    else:
        c = cost(offer, inp["sources"], mode, inst, t["broker_count"], gb, db["cluster_nodes"])
    if t["instance"] and t["instance"] != sizing["recommended_instance"]:
        note = (
            f"{'costed' if c['computed'] else 'priced inputs are for'} the requested "
            f"{t['instance']}, not the recommended {sizing['recommended_instance']}"
        )
        if order.index(inst) < order.index(sizing["recommended_instance"]):
            below = (
                "the default-limits size"
                if sizing["range"]["upper_bound"]["instance"]
                else "the recommended size (no size holds the workload on its defaults)"
            )
            note += (
                f"; it is below {below}, so it needs every limits_to_raise "
                "value set and a load test of the workload that validates it before cutover"
            )
        elif sizing["limits_to_raise"]:
            note += "; set its limits_to_raise values and load-test before cutover"
        (c["target"] if c["computed"] else c)["note"] = note
    if inp["new_secrets"] is not None:
        sm_offer = None
        if secrets_prices is not None and secrets_error is None:
            try:
                sm_offer = parse_secrets_offer(secrets_prices, inp["region"])
            except InputError as e:
                secrets_error = str(e)
        c["secrets"] = secrets_cost(inp["region"], inp["new_secrets"], sm_offer, secrets_error)
    elif secrets_prices is not None or secrets_error is not None:
        c["secrets_note"] = (
            "a Secrets Manager price file was given but the input has no secrets_manager, so no "
            "secrets line; with simple authentication, or an admin kept with OAuth 2.0, set "
            "secrets_manager.new_secrets"
        )
    echo = {k: (float(v) if isinstance(v, Decimal) else v) for k, v in inp["workload"].items()}
    return 0, {
        "sizing": sizing,
        "cost": c,
        "inputs_echo": {"region": inp["region"], "deployment_mode": mode, "workload": echo},
    }


class ArgumentParser(argparse.ArgumentParser):
    """argparse with its error message escaped (shown): an argument it quotes, such as an
    unrecognized one, cannot forge a line on stderr."""

    def error(self, message: str) -> NoReturn:
        super().error(shown(message))


def write_output(path: str, text: str) -> bool:
    """Write the output file; False (with the reason on stderr) when it cannot be written."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError as e:
        print(f"FATAL: cannot write the output file: {e.strerror}", file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the process exit code."""
    ap = ArgumentParser(
        prog=shown(Path(sys.argv[0]).name),
        description="Size an Amazon MQ for RabbitMQ target and estimate cost.",
    )
    ap.add_argument("--input", required=True, help="plan-inputs.json")
    ap.add_argument("-o", "--output", help="write JSON here (default, or -, stdout)")
    ap.add_argument(
        "--prices",
        help="the Region's AWS Price List offer file for Amazon MQ (index.json); without it the "
        "output has no cost figure",
    )
    ap.add_argument(
        "--secrets-prices",
        help="the Region's AWS Price List offer file for AWSSecretsManager (index.json); prices "
        "cost.secrets when the input has secrets_manager",
    )
    args = ap.parse_args(argv)
    if args.output == "-":  # "-" means standard output, never a file named "-"
        args.output = None
    out_path = Path(args.output).resolve() if args.output else None
    protected = (args.input, args.prices, args.secrets_prices, LIMITS_FILE, __file__)
    if out_path and (
        out_path.is_relative_to(SKILL_ROOT)  # any file of the skill, symlinks resolved
        or any(
            out_path == Path(x).resolve()
            or (out_path.exists() and Path(x).exists() and out_path.samefile(x))
            for x in protected
            if x
        )
    ):
        print(
            "FATAL: --output names an input file or a path inside the skill; refusing to "
            "overwrite it",
            file=sys.stderr,
        )
        return 2

    def optional(path: str | None) -> tuple[Any, str | None]:
        """An offer file, or why it could not be read (the sizing still runs)."""
        try:
            return (load_json(path, MAX_PRICES_BYTES) if path else None), None
        except InputError as e:
            return None, str(e)

    try:
        prices, price_error = optional(args.prices)
        sm_prices, sm_error = optional(args.secrets_prices)
        code, out = run(
            load_json(args.input, MAX_INPUT_BYTES),
            prices,
            price_error,
            sm_prices,
            sm_error,
            warn=lambda line: print(line, file=sys.stderr),
        )
    except InputError as e:
        print(f"FATAL: {shown(str(e))}", file=sys.stderr)
        if args.output:  # never leave an older result behind
            doc: dict[str, Any] = {"error": str(e), "exit_code": 2}
            if e.input_warnings:
                doc["input_warnings"] = e.input_warnings
            if e.input_warnings_omitted:
                doc["input_warnings_omitted"] = e.input_warnings_omitted
            write_output(args.output, json.dumps(doc, indent=2))
        return 2
    text = json.dumps(out, indent=2, sort_keys=True)
    if code != 0:
        print(text)
        if args.output and not write_output(args.output, text):  # never leave an older result
            return 2
        return code
    if args.output:
        if not write_output(args.output, text):
            return 2
        total = (
            f"{out['cost']['target']['total_monthly']} USD/month"
            if out["cost"]["computed"]
            else "cost not computed"
        )
        print(
            f"sizing and cost written to {shown(args.output)}: recommended {out['sizing']['recommended_instance']} "
            f"({out['sizing']['deployment_mode']}), target {total}"
            + (
                f"; {len(out['input_warnings']) + out.get('input_warnings_omitted', 0)}"
                " unknown field(s) ignored, see input_warnings"
                if out.get("input_warnings")
                else ""
            )
        )
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
