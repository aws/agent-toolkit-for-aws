"""Price model inference: Bedrock per token, or a SageMaker endpoint instance per hour.

Usage:
    python get_inference_prices.py bedrock --region <region> --model-id <id>[,<id>...]
        [--input-tokens <n> --output-tokens <n>] [--unit <name>] [--units-per-month <n>]
    python get_inference_prices.py sagemaker --region <region> --instance-types <type>[,<type>...]
        [--hours-per-month <n>] [--benchmark <type>=<concurrency>,<tokens/s per user>,<ttft s> ...
         [--input-tokens <n>] --output-tokens <n> [--unit <name>] [--units-per-month <n>]
         [--max-ttft-seconds <s>]]
    python get_inference_prices.py compare --region <region> --model-id <bedrock id>
        --instance-type <type> --input-tokens <n> --output-tokens <n> [--unit <name>]
        [--concurrency <n> --throughput-per-user <tokens/s> --ttft-seconds <s>
         | --requests-per-second <n>]

bedrock:
    --model-id takes the invocation_id the calling skill resolved for the region
    (or a bare Bedrock model id), and prices it at the rate of the route that id is
    billed on: an id with the `global.` prefix at the global cross-Region rate; a
    bare model id or an id with a geographic prefix (`us.`, `eu.`, `apac.`, ...) at
    the rate of the region the call is made from. Only that route's rates are
    returned. Rates are standard on-demand tokens, including those the Price List
    publishes under bedrock-mantle usage types: per-token pricing is the same on
    bedrock-runtime and bedrock-mantle, and some models publish their rates only there.

    The Price List names a model by a display name in its `model` attribute
    (`Nova 2.0 Lite`), not by the Bedrock model id, and no API maps one to the
    other. ../assets/bedrock-price-names.json maps a model id to the service code
    and `model` value that carry its token prices, for names no rule below finds
    (Bedrock's modelName `DeepSeek-R1` is published as `R1`). An entry is added
    when a Price List usagetype or `model` value identifies the same model as the
    Bedrock id from ListFoundationModels, or as an id the bedrock-mantle endpoint
    lists (GET /v1/models), which for some models differs from the bedrock-runtime id.
    A model id the table does not hold is looked up live (PriceNames): the published
    `model` values of both Bedrock service codes that are the model id, are the
    model's Bedrock modelName (GetFoundationModel in --region), or equal the
    modelName, or the provider and the modelName, apart from case, separators, and
    a `v` before a version number (`OpenAI GPT-6.1 Sol` for `GPT-6.1 Sol`). The
    first of them with a rate on the id's route prices it (`price_name_source`
    names the rule, or `name_table`); when two publish different rates for the
    route, none is used. Names are never matched by similarity.
    Each priced model also gets `per_1k_tokens`: its input and output rates (and its
    long-context rates, when published) in USD per 1,000 tokens, converted from the
    unit each is published in.
    --input-tokens and --output-tokens are per unit of the user's work, named by
    --unit (default `request`): an article, a scan, a conversation. A unit that
    takes several calls counts the tokens of all of them. With them each model gets
    a cost per unit, and with --units-per-month also a monthly cost. Costs are
    computed exactly and rounded once: per unit to 8 decimal places, per month
    half-up to the cent.

Every rate is reported exactly as the Price List publishes it, as
{"usd": "<published decimal string>", "unit": "<published unit>"}, for example
{"usd": "0.0000600000", "unit": "1K tokens"} or {"usd": "1.5150000000", "unit":
"Hrs"}. Only `per_1k_tokens` and the estimates convert a rate to another unit.
An entry with no price (any status but `priced`) carries `pricing_page`, the public
Bedrock or SageMaker AI pricing page, for the calling skill to link.

sagemaker:
    Prices each instance type for a SageMaker real-time endpoint (the Price List
    `Hosting` component) in the region, and the monthly cost of one instance
    for --hours-per-month hours (default 730, a month of 24x7 use), rounded
    half-up to the cent.

    With one --benchmark per measured instance type (its concurrency, output tokens
    per second for each user, and time to the first token, as the hub BenchmarkMetrics
    publish them) and --output-tokens per unit, each measured entry also gets
    `units_per_month_per_instance`, the units one instance serves at that load (the
    formula under compare). With --units-per-month it gets `at_volume`: the instances
    the volume needs (rounded up), their monthly cost, and `usd_per_unit`, that cost
    per unit of the user's work at the volume (the month's cost / --units-per-month),
    and with --input-tokens too, `per_1k_tokens`, that cost per 1,000 input and per
    1,000 output tokens the volume sends. An endpoint bills per hour, not per token, so the cost is split by the
    measured time of one request: the time to first token reads the input, and
    output tokens / throughput per user writes the output. `recommendation` names the
    measured type with the lowest cost at the volume (`lowest_cost_at_volume`; fewer
    instances, then the lower hourly price, break a tie), without a volume the lowest
    hourly measured type (`lowest_hourly_measured`), and with no measured type the
    lowest hourly listed type (`lowest_hourly_unmeasured`). --max-ttft-seconds leaves
    out measured types whose time to the first token is above it (`over_max_ttft`), and a
    measured type that serves less than one unit a month is left out too
    (`serves_under_one_unit`). When that leaves out every measured type,
    `recommendation.instance_type` and `recommendation.basis` are null, and when
    --max-ttft-seconds left out a type, `fastest_measured` names the `over_max_ttft`
    type with the shortest time to the first token.

compare:
    Prices one model on its two routes, a Bedrock invocation id per token and a
    SageMaker endpoint instance type per hour, and reports the daily volume at
    which they cost the same, in units of the user's work a day
    (`breakeven_units_per_day`, for one instance running 24 hours). --input-tokens and
    --output-tokens are the tokens of one unit, named by --unit (default `request`);
    `bedrock_usd_per_unit` is what one unit costs on Bedrock.
    The calling skill passes the same model on both routes. With the instance's
    measured --concurrency, --throughput-per-user (output tokens per second for
    each user), and --ttft-seconds (time to the first token), as the hub
    BenchmarkMetrics publish them, the output also gives the units one instance
    serves a day at that load (`units_per_day_per_instance`), a unit taken as one
    request:

        requests per second = concurrency / (ttft + output tokens / throughput per user)

    over 24 hours, which assumes the benchmark's prompt sizes. An endpoint's cost rises one whole instance at a time, so with a capacity
    the output also gives the volume from which the endpoint costs less at every
    volume (`endpoint_cheaper_from_units_per_day`): between
    one instance's capacity and that volume, each added instance makes Bedrock
    per-token pricing cheaper again for a while. A benchmark run of the endpoint
    measures requests per second directly; pass it as --requests-per-second instead
    of the three values. When the break-even is at or above that capacity, the
    endpoint costs more at every volume it can serve. `summary` states the
    thresholds in units a day, for the customer.

Output:
    One JSON object with region, source, and models (bedrock), instance_types
    (sagemaker), or comparison (compare, with status `compared` or
    `not_comparable`). A Bedrock entry's `rates` maps `input`, `output`,
    `long_context_input`, and `long_context_output` to published rates; a
    SageMaker entry's `rate` is the published hourly price. Every entry carries a
    status: `priced`, `no_price_name` (bedrock:
    no Price List name to price the model by: none in the name table and none
    published that matches it, or `price_name_candidates`, several matching names
    that publish different rates for the route), `not_priced_in_region`, `no_price_for_scope`
    (bedrock: the model is priced in the region, but not on the route this id is
    billed on). A Bedrock entry that is not `priced` may carry `price_name_errors`,
    the name-lookup calls that failed. A Bedrock entry may also carry `other_rates`: standard on-demand rates of the route that are
    not text tokens (for example per second of input video).

Calls the read-only pricing:GetProducts API, on the us-east-1 Price List
endpoint, whatever --region is. For a Bedrock model id the name table does not
hold, it also calls the read-only pricing:GetAttributeValues (same endpoint) and
bedrock:GetFoundationModel (in --region); a failure of either is reported in
`price_name_errors`, not as an exit 1. Exits 0 when it printed a result, 1 on an AWS
error or an invalid combination of arguments, and 2 when argparse rejects an
argument.
"""

import argparse
import decimal
import json
import os
import re
import sys
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

import boto3
import botocore.exceptions

# `python -I` drops the script directory from sys.path, and `price_list.py` is in that directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from price_list import (  # noqa: E402
    SOURCE,
    cost_for_tokens,
    exact,
    get_products,
    is_token_price,
    make_client,
    published,
    term_filters,
    usd_cents,
    usd_fine,
)

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

NAME_TABLE = Path(__file__).resolve().parent.parent / "assets" / "bedrock-price-names.json"
NAME_TABLE_FIELDS = ("model_id", "model_name", "service_code", "price_list_model")
BEDROCK_SERVICE_CODES = ("AmazonBedrock", "AmazonBedrockFoundationModels")
SAGEMAKER_SERVICE_CODE = "AmazonSageMaker"
ON_DEMAND_FEATURE = "On-demand Inference"
GLOBAL_PREFIX = "global"
# The prefixes of system-defined inference profile ids (ListInferenceProfiles); no
# provider uses these names.
PROFILE_PREFIXES = ("global", "us", "us-gov", "eu", "apac", "au", "jp", "ca", "in")
# Usage types with these markers are the batch, priority, flex, and prompt-caching
# rates, not standard on-demand tokens.
EXCLUDED_USAGE_MARKERS = ("batch", "priority", "flex", "cache")
# The marker of rates published for the bedrock-mantle endpoint. AWS documents per-token pricing
# for a model as the same on bedrock-runtime and bedrock-mantle, and some models publish their
# standard rates only under this marker. Its standard on-demand rows carry no `feature`
# attribute and end in `-standard`.
MANTLE_MARKER = "-mantle-"
MANTLE_STANDARD_SUFFIX = "-standard"
# inferenceType of text-token rates (lowercased) and the direction each bills.
TEXT_TOKEN_TYPES = {
    "input tokens": "input",
    "output tokens": "output",
    "input tokens global": "input",
    "output tokens global": "output",
    "text input token": "input",
    "text output token": "output",
    "text input tokens": "input",
    "text output tokens": "output",
}
# The direction of a mantle token rate published with no inferenceType, from its usage type.
MANTLE_TOKEN_DIRECTIONS = {"-input-tokens-": "input", "-output-tokens-": "output"}
# What normalized_name ignores in a model name: runs of spaces, hyphens, and underscores, and a
# `v` right before a version number.
NAME_SEPARATORS = re.compile(r"[\s\-_]+")
VERSION_V = re.compile(r"\bv(?=\d)")
HOUR_UNITS = ("Hrs", "Hours")
DEFAULT_HOURS_PER_MONTH = 730
# Upper bound for a measured speed or time; far above any real benchmark, it keeps the arithmetic finite.
MAX_MEASUREMENT = 1_000_000_000


def load_name_table(path=NAME_TABLE):
    """Return {bedrock model id: (service code, Price List model)} from the name table.

    Raises ValueError for an entry with a missing or empty field, an unknown service
    code, or a model id that appears twice, so a bad edit fails loudly instead of
    turning the model into `no_price_name`.
    """
    table = {}
    for entry in json.loads(Path(path).read_text(encoding="utf-8")):
        if any(
            not isinstance(entry.get(field), str) or not entry[field] for field in NAME_TABLE_FIELDS
        ):
            raise ValueError(f"name table entry is missing a field: {entry}")
        if entry["service_code"] not in BEDROCK_SERVICE_CODES:
            raise ValueError(f"unknown service code in name table: {entry}")
        if entry["model_id"] in table:
            raise ValueError(f"model id appears twice in name table: {entry['model_id']}")
        table[entry["model_id"]] = (entry["service_code"], entry["price_list_model"])
    return table


def normalized_name(name):
    """A model name compared without case, separators, or a `v` before a version number.

    `GPT 5.5` and `GPT-5.5`, and `Pegasus v1.2` and `Pegasus 1.2`, compare equal; word order,
    words, and digits are kept, so `Nova 2 Sonic` and `Nova Sonic 2.0` do not.
    """
    collapsed = NAME_SEPARATORS.sub(" ", name.casefold()).strip()
    return VERSION_V.sub("", collapsed)


class PriceNames:
    """Finds the Price List `model` value of a Bedrock model id that the name table does not hold.

    Reads the published `model` values of both Bedrock service codes (pricing:GetAttributeValues)
    and the model's own name and provider (bedrock:GetFoundationModel in the priced region), and
    keeps every published value that names the model by one of three exact rules, in this order:
    the value is the model id; it is the Bedrock model name; it is the model name, or the provider
    and the model name, compared by normalized_name. Both calls are read-only. A call that fails
    leaves its rules out and is reported, so the model can still be found by the others.
    """

    def __init__(self, session, client):
        self.session = session
        self.client = client
        self.published = None
        # Why the published names could not be read, once a run.
        self.list_errors = []

    def published_names(self):
        """{Price List `model` value: [service codes that publish it]}, read once a run."""
        if self.published is None:
            self.published = {}
            for service_code in BEDROCK_SERVICE_CODES:
                try:
                    paginator = self.client.get_paginator("get_attribute_values")
                    for page in paginator.paginate(ServiceCode=service_code, AttributeName="model"):
                        for value in page.get("AttributeValues", []):
                            self.published.setdefault(value["Value"], []).append(service_code)
                except botocore.exceptions.ClientError as error:
                    self.list_errors.append(
                        f"pricing:GetAttributeValues ({error.response['Error']['Code']})"
                    )
                except botocore.exceptions.BotoCoreError as error:
                    self.list_errors.append(f"pricing:GetAttributeValues ({type(error).__name__})")
        return self.published

    def model_name(self, model_id, region):
        """(model name, provider name, error) from bedrock:GetFoundationModel; the name and provider
        are None when it does not name the model, and the error is None unless the call failed."""
        try:
            details = self.session.client("bedrock", region_name=region).get_foundation_model(
                modelIdentifier=model_id
            )["modelDetails"]
        except botocore.exceptions.ClientError as error:
            code = error.response["Error"]["Code"]
            # A model Bedrock does not list under this id (a bedrock-mantle id) is not an error.
            if code in ("ValidationException", "ResourceNotFoundException"):
                return None, None, None
            return None, None, f"bedrock:GetFoundationModel ({code})"
        except botocore.exceptions.BotoCoreError as error:
            return None, None, f"bedrock:GetFoundationModel ({type(error).__name__})"
        return details.get("modelName"), details.get("providerName"), None

    def candidates(self, model_id, region):
        """([(service code, Price List model, rule)] that name the model, best rule first; the Bedrock
        model name read, or None; and the calls that failed)."""
        published = self.published_names()
        name, provider, error = self.model_name(model_id, region)
        errors = self.list_errors + ([error] if error else [])
        rules = [("model_id", lambda value: value == model_id)]
        if name:
            wanted = {normalized_name(name)}
            if provider:
                wanted.add(normalized_name(f"{provider} {name}"))
            rules.append(("bedrock_model_name", lambda value: value == name))
            rules.append(("normalized_model_name", lambda value: normalized_name(value) in wanted))
        found, seen = [], set()
        for rule, matches in rules:
            for value in sorted(published):
                if not matches(value):
                    continue
                for service_code in published[value]:
                    if (service_code, value) not in seen:
                        seen.add((service_code, value))
                        found.append((service_code, value, rule))
        return found, name, errors


def split_invocation_id(invocation_id):
    """Return (model id, pricing scope) for a model id or an inference profile id."""
    prefix, _, rest = invocation_id.partition(".")
    if rest and prefix in PROFILE_PREFIXES:
        scope = "global" if prefix == GLOBAL_PREFIX else "regional"
        return rest, scope
    return invocation_id, "regional"


def is_mantle(attributes):
    """Whether a product is a rate published for the bedrock-mantle endpoint."""
    return MANTLE_MARKER in attributes.get("usagetype", "").lower()


def standard_on_demand(attributes):
    """Return the scope (`regional` or `global`) of a standard on-demand product, else None."""
    usage_type = attributes.get("usagetype", "").lower()
    feature = attributes.get("feature")
    # Nova 2.0 Lite publishes its global cross-Region token rates with no feature
    # attribute; its other feature-less rows are RFT training hours and grounding.
    # Mantle standard rows carry no feature attribute either.
    mantle_standard = (
        feature is None and is_mantle(attributes) and usage_type.endswith(MANTLE_STANDARD_SUFFIX)
    )
    if (
        feature != ON_DEMAND_FEATURE
        and not (feature is None and "cross-region-global" in usage_type)
        and not mantle_standard
    ):
        return None
    if any(marker in usage_type for marker in EXCLUDED_USAGE_MARKERS):
        return None
    return "global" if "global" in usage_type else "regional"


def token_direction(attributes):
    """Return `input` or `output` for a text-token product, else None."""
    inference_type = (attributes.get("inferenceType") or "").lower()
    if inference_type in TEXT_TOKEN_TYPES:
        return TEXT_TOKEN_TYPES[inference_type]
    if not inference_type and is_mantle(attributes):
        usage_type = attributes.get("usagetype", "").lower()
        for marker, direction in MANTLE_TOKEN_DIRECTIONS.items():
            if marker in usage_type:
                return direction
    return None


def token_price_key(attributes):
    """Return (scope, context, direction) for a standard on-demand text-token price, else None."""
    scope = standard_on_demand(attributes)
    direction = token_direction(attributes)
    if scope is None or direction is None:
        return None
    usage_type = attributes.get("usagetype", "").lower()
    context = "long_context" if "long_ctx" in usage_type or "long-ctx" in usage_type else "standard"
    return scope, context, direction


def collect_token_rates(products):
    """Return a model's published text-token rates by (scope, context, direction).

    A model may publish one rate under both a bedrock-runtime and a bedrock-mantle usage
    type, at the same price; the runtime row is reported, and a mantle row fills a key
    only the mantle endpoint publishes.
    """
    rates: dict = {}
    mantle: dict = {}
    for product in products:
        key = token_price_key(product["attributes"])
        if key is None:
            continue
        target = mantle if is_mantle(product["attributes"]) else rates
        for price in product["prices"]:
            if is_token_price(price):
                target[key] = published(price)
    return {**mantle, **rates}


def collect_other_rates(products, scope):
    """List the standard on-demand rates of one scope that are not text tokens (images, video, audio)."""
    other = []
    for product in products:
        attributes = product["attributes"]
        if standard_on_demand(attributes) != scope:
            continue
        inference_type = attributes.get("inferenceType") or ""
        if token_direction(attributes) is not None:
            continue
        for price in product["prices"]:
            other.append({"inference_type": inference_type, **published(price)})
    unique = {json.dumps(item, sort_keys=True) for item in other}
    return sorted(
        (json.loads(item) for item in unique),
        key=lambda item: (item["inference_type"], item["unit"]),
    )


def shape_rates(rates, scope):
    """Turn the rates of one pricing scope into {field: published rate}."""
    prices = {}
    for (rate_scope, context, direction), rate in sorted(rates.items()):
        if rate_scope == scope:
            prices[direction if context == "standard" else f"long_context_{direction}"] = rate
    return prices


def cost_per_unit(rate_set, input_tokens, output_tokens):
    """Return (exact cost of one unit, None), or (None, the direction with no rate)."""
    total = Decimal(0)
    for tokens, field in ((input_tokens, "input"), (output_tokens, "output")):
        if not tokens:
            # No tokens in this direction: nothing to bill, whether or not it has a rate.
            continue
        cost = cost_for_tokens(tokens, rate_set.get(field))
        if cost is None:
            # A missing rate is not a zero cost.
            return None, field
        total += cost
    return total, None


def per_1k_tokens(rate_set):
    """The input and output rates, standard and long-context, in USD per 1,000 tokens, whatever unit
    each is published in."""
    found = {}
    for field in ("input", "output", "long_context_input", "long_context_output"):
        cost = cost_for_tokens(1000, rate_set.get(field))
        if cost is not None:
            found[field] = usd_fine(cost)
    return found


def estimate(rate_set, args):
    """Return the per-unit and monthly cost at the requested token volume, or None."""
    if args.input_tokens is None and args.output_tokens is None:
        return None
    per_unit, missing = cost_per_unit(rate_set, args.input_tokens, args.output_tokens)
    if missing:
        return {"unit": args.unit, "usd_per_unit": None, "missing_rate": missing}
    result = {
        "unit": args.unit,
        "input_tokens_per_unit": args.input_tokens,
        "output_tokens_per_unit": args.output_tokens,
        "usd_per_unit": usd_fine(per_unit),
    }
    if args.units_per_month is not None:
        result["units_per_month"] = args.units_per_month
        result["usd_per_month"] = usd_cents(per_unit * args.units_per_month)
    return result


def read_rates(client, region, service_code, price_name, scope):
    """(every text-token rate in the region, the route's shaped rates, the route's other rates)."""
    products = get_products(client, service_code, term_filters(regionCode=region, model=price_name))
    rates = collect_token_rates(products)
    return rates, shape_rates(rates, scope), collect_other_rates(products, scope)


# The public pricing pages a calling skill links when the Price List gives no price: the customer
# can still read the rate there.
BEDROCK_PRICING_PAGE = "https://aws.amazon.com/bedrock/pricing/"
SAGEMAKER_PRICING_PAGE = "https://aws.amazon.com/sagemaker/ai/pricing/"


def with_pricing_page(entry, page):
    """`entry` with `pricing_page` set when it holds no price."""
    if entry.get("status") != "priced":
        entry["pricing_page"] = page
    return entry


def finish_entry(entry, rates, prices, other, args):
    """Set the status, rates, and estimate of an entry from the rates its Price List name read."""
    if not rates and not other:
        entry["status"] = "not_priced_in_region"
    elif not prices and not other:
        entry["status"] = "no_price_for_scope"
    else:
        entry["status"] = "priced"
        entry["rates"] = prices
        per_1k = per_1k_tokens(prices)
        if per_1k:
            entry["per_1k_tokens"] = per_1k
        cost = estimate(prices, args)
        if cost:
            entry["estimate"] = cost
    if other and entry["status"] == "priced":
        entry["other_rates"] = other
    return entry


def price_bedrock_model(client, region, invocation_id, name_table, args, names=None):
    """Price one Bedrock model id or invocation id in a region; an entry with no price carries the
    Bedrock pricing page (`pricing_page`)."""
    return with_pricing_page(
        _price_bedrock_model(client, region, invocation_id, name_table, args, names),
        BEDROCK_PRICING_PAGE,
    )


def _price_bedrock_model(client, region, invocation_id, name_table, args, names=None):
    """Price one Bedrock model id or invocation id in a region.

    The name table gives the Price List name when it holds the model id. Otherwise `names` (a
    PriceNames) finds the published names that match the model exactly, and the one with rates on
    this id's route is used. When two of them publish different rates for the route, the price is
    not guessed: the entry is `no_price_name` with the names in `price_name_candidates`.
    """
    model_id, scope = split_invocation_id(invocation_id)
    entry = {"requested_id": invocation_id, "model_id": model_id, "pricing_scope": scope}
    if model_id in name_table:
        service_code, price_name = name_table[model_id]
        entry.update(
            {
                "service_code": service_code,
                "price_list_model": price_name,
                "price_name_source": "name_table",
            }
        )
        return finish_entry(  # type: ignore[call-arg]
            entry, *read_rates(client, region, service_code, price_name, scope), args
        )
    if names is None:
        entry["status"] = "no_price_name"
        return entry
    candidates, bedrock_name, errors = names.candidates(model_id, region)
    if bedrock_name:
        entry["bedrock_model_name"] = bedrock_name
    read = [
        (
            service_code,
            price_name,
            rule,
            read_rates(client, region, service_code, price_name, scope),
        )
        for service_code, price_name, rule in candidates
    ]
    on_route = [item for item in read if item[3][1] or item[3][2]]
    if len({json.dumps(item[3][1:], sort_keys=True) for item in on_route}) > 1:
        entry["status"] = "no_price_name"
        entry["price_name_candidates"] = [
            {"service_code": item[0], "price_list_model": item[1]} for item in on_route
        ]
        return entry
    in_region = [item for item in read if item[3][0] or item[3][2]]
    chosen = (on_route or in_region or read or [None])[0]  # type: ignore[list-item]
    if chosen is None:
        entry["status"] = "no_price_name"
    else:
        service_code, price_name, rule, found = chosen
        entry.update(
            {
                "service_code": service_code,
                "price_list_model": price_name,
                "price_name_source": rule,
            }
        )
        finish_entry(entry, *found, args)  # type: ignore[call-arg]
    if errors and entry["status"] != "priced":
        # A failed lookup may be why no name, or no rate, was found.
        entry["price_name_errors"] = errors
    return entry


def price_instance_type(client, region, instance_type, args):
    """Price one SageMaker real-time endpoint instance type in a region."""
    instance_type = instance_type.strip().lower()
    entry = {"instance_type": instance_type}
    products = get_products(
        client,
        SAGEMAKER_SERVICE_CODE,
        term_filters(regionCode=region, instanceName=instance_type, component="Hosting"),
    )
    hourly = [
        (product["attributes"], published(price))
        for product in products
        for price in product["prices"]
        if price["unit"] in HOUR_UNITS
    ]
    if not hourly:
        entry["status"] = "not_priced_in_region"
        return with_pricing_page(entry, SAGEMAKER_PRICING_PAGE)
    attributes, rate = hourly[0]
    entry.update(
        {
            "status": "priced",
            "rate": rate,
            "hours_per_month": args.hours_per_month,
            "usd_per_month": usd_cents(exact(rate["usd"]) * args.hours_per_month),
            "gpu": attributes.get("gpu"),
            "gpu_memory": attributes.get("gpuMemory"),
            "vcpu": attributes.get("vCpu"),
            "memory": attributes.get("memory"),
        }
    )
    return entry


def money(value):
    """A cent amount for the summary, with thousands separators ("1,105.95")."""
    return f"{Decimal(usd_cents(value)):,.2f}"


def count(value):
    """A whole number for the summary, with thousands separators."""
    return f"{int(value):,}"


def plural(unit, number):
    """The unit, plural for a count other than one: its last word, the noun of a singular noun
    phrase ("support ticket" to "support tickets", "reply" to "replies", "class" to "classes"). A
    word ending in a single "s" is taken as plural already ("scans")."""
    head, space, word = unit.rpartition(" ")
    if number == 1 or not word or (word.endswith("s") and not word.endswith("ss")):
        return unit
    if len(word) > 1 and word.endswith("y") and word[-2] not in "aeiou":
        word = word[:-1] + "ies"
    elif word.endswith(("ss", "ch", "sh", "x", "z")):
        word += "es"
    else:
        word += "s"
    return head + space + word


def plain_number(value):
    """A number as given, in plain notation ("0.62", "20"), never scientific."""
    return f"{exact(value).normalize():f}"


def measured_capacity(
    concurrency, throughput_per_user, ttft_seconds, output_tokens, hours_per_month
):
    """Units a month one instance serves with `concurrency` requests in flight, each taking the time
    to the first token plus its output tokens at the per-user throughput."""
    seconds_per_unit = exact(ttft_seconds) + exact(output_tokens) / exact(throughput_per_user)
    return int(Decimal(concurrency) / seconds_per_unit * hours_per_month * 3600)


def units_per_day_per_instance(args):
    """Units a day one instance serves at the measured load, or None without one."""
    if args.requests_per_second is not None:
        return int(exact(args.requests_per_second) * 24 * 3600)
    if args.concurrency is None:
        return None
    return measured_capacity(
        args.concurrency, args.throughput_per_user, args.ttft_seconds, args.output_tokens, 24
    )


def endpoint_per_1k_tokens(
    month, units_per_month, input_tokens, output_tokens, throughput_per_user, ttft_seconds
):
    """The endpoint's cost at the volume per 1,000 input and per 1,000 output tokens, or None.

    An endpoint bills by the hour, not by the token, so the month's cost is split by the measured
    time one request takes: the time to the first token reads the input, and the rest writes the
    output (output tokens / throughput per user). Each share is divided by the tokens of its
    direction the volume sends a month. A direction with no tokens takes no share.
    """
    if input_tokens is None or not (input_tokens or output_tokens):
        return None
    reading = exact(ttft_seconds) if input_tokens else Decimal(0)
    writing = exact(output_tokens) / exact(throughput_per_user) if output_tokens else Decimal(0)
    if not reading + writing:
        return None
    found = {}
    for field, tokens, seconds in (
        ("input", input_tokens, reading),
        ("output", output_tokens, writing),
    ):
        if tokens:
            share = month * seconds / (reading + writing)
            found[field] = usd_fine(share / (Decimal(units_per_month) * tokens) * 1000)
    return found


def size_instance_types(entries, args):
    """Add each measured instance's capacity and the instances and cost the volume needs, and pick the
    instance type to recommend."""
    for entry in entries:
        benchmark = args.benchmarks.get(entry["instance_type"])
        if benchmark is None or entry["status"] != "priced":
            continue
        concurrency, throughput, ttft = benchmark
        entry["benchmark"] = {
            "concurrency": concurrency,
            "throughput_per_user": throughput,
            "ttft_seconds": ttft,
        }
        capacity = measured_capacity(
            concurrency, throughput, ttft, args.output_tokens, args.hours_per_month
        )
        entry["units_per_month_per_instance"] = capacity
        if args.units_per_month is not None and capacity > 0:
            instances = max(1, -(-args.units_per_month // capacity))
            month = exact(entry["rate"]["usd"]) * args.hours_per_month * instances
            entry["at_volume"] = {
                "unit": args.unit,
                "units_per_month": args.units_per_month,
                "instances": instances,
                "usd_per_month": usd_cents(month),
                "usd_per_unit": usd_fine(month / Decimal(args.units_per_month)),
            }
            per_1k = endpoint_per_1k_tokens(
                month, args.units_per_month, args.input_tokens, args.output_tokens, throughput, ttft
            )
            if per_1k:
                entry["at_volume"]["per_1k_tokens"] = per_1k
    priced = [entry for entry in entries if entry["status"] == "priced"]
    benchmarked = [entry for entry in priced if "benchmark" in entry]
    # A measured type that serves less than one unit a month cannot carry any volume.
    under_one_unit = [entry for entry in benchmarked if entry["units_per_month_per_instance"] == 0]
    measured = [entry for entry in benchmarked if entry not in under_one_unit]
    too_slow = []
    if args.max_ttft_seconds is not None:
        limit = exact(args.max_ttft_seconds)
        too_slow = [
            entry for entry in measured if exact(entry["benchmark"]["ttft_seconds"]) > limit
        ]
        measured = [entry for entry in measured if entry not in too_slow]
    hourly = lambda entry: exact(entry["rate"]["usd"])
    if measured and args.units_per_month is not None:
        best = min(
            measured,
            key=lambda e: (
                exact(e["at_volume"]["usd_per_month"]),
                e["at_volume"]["instances"],
                hourly(e),
            ),
        )
        basis = "lowest_cost_at_volume"
    elif measured:
        best, basis = min(measured, key=hourly), "lowest_hourly_measured"
    elif benchmarked:
        # Every measured type is left out (slower to the first token than the limit, or serving less
        # than one unit a month); an unmeasured type is not known to do better.
        best, basis = None, None
    else:
        unmeasured = [entry for entry in priced if "benchmark" not in entry]
        best = min(unmeasured, key=hourly) if unmeasured else None
        basis = "lowest_hourly_unmeasured" if best else None
    recommendation = {"instance_type": best["instance_type"] if best else None, "basis": basis}
    if under_one_unit:
        recommendation["serves_under_one_unit"] = [
            entry["instance_type"] for entry in under_one_unit
        ]
    if args.max_ttft_seconds is not None:
        recommendation["max_ttft_seconds"] = args.max_ttft_seconds
        recommendation["over_max_ttft"] = [entry["instance_type"] for entry in too_slow]
        if best is None and too_slow:
            # Ties on the time to the first token go to the lower hourly price.
            fastest = min(
                too_slow, key=lambda e: (exact(e["benchmark"]["ttft_seconds"]), hourly(e))
            )
            recommendation["fastest_measured"] = {
                "instance_type": fastest["instance_type"],
                "ttft_seconds": fastest["benchmark"]["ttft_seconds"],
            }
    return recommendation


def measured_load(args):
    """The load the capacity was measured at, for the summary."""
    if args.requests_per_second is not None:
        rate = exact(args.requests_per_second)
        return f"{plain_number(rate)} {plural('request', rate)} a second"
    return f"{args.concurrency} concurrent {plural('request', args.concurrency)}"


def units_text(units, args):
    """`2,400 recipes`, a number of units in the user's unit."""
    return f"{count(units)} {plural(args.unit, units)}"


def compare_routes(client, args, names=None):
    """Compare one model on Bedrock per token and on one endpoint instance type per hour, per day in
    units of the user's work."""
    args.model_ids, args.instance_types = [args.model_id], [args.instance_type]
    args.units_per_month, args.hours_per_month = None, DEFAULT_HOURS_PER_MONTH
    bedrock = price_bedrock_model(
        client, args.region, args.model_id, load_name_table(), args, names
    )
    endpoint = price_instance_type(client, args.region, args.instance_type, args)
    comparison = {"bedrock": bedrock, "endpoint": endpoint}
    if bedrock["status"] != "priced" or endpoint["status"] != "priced":
        comparison["status"] = "not_comparable"
        return comparison
    if not args.input_tokens and not args.output_tokens:
        comparison.update(
            {
                "status": "not_comparable",
                "reason": f"a {args.unit} with no tokens costs nothing per token",
            }
        )
        return comparison
    per_unit, missing = cost_per_unit(bedrock["rates"], args.input_tokens, args.output_tokens)
    if missing:
        comparison.update({"status": "not_comparable", "missing_rate": missing})
        return comparison
    hourly = exact(endpoint["rate"]["usd"])
    instance_day = hourly * 24
    # Decimal // truncates toward zero, so round the quotient up explicitly.
    breakeven = int((instance_day / per_unit).to_integral_value(rounding=ROUND_CEILING))
    capacity = units_per_day_per_instance(args)
    name, rate = endpoint["instance_type"], f"${money(hourly)} an hour"
    mix = f"about {count(args.input_tokens)} input and {count(args.output_tokens)} output tokens per {args.unit}"
    if capacity == 0:
        comparison.update(
            {
                "status": "not_comparable",
                "reason": f"at the measured speed one instance serves less than one {args.unit} a day",
            }
        )
        return comparison
    comparison.update(
        {
            "status": "compared",
            "unit": args.unit,
            "tokens_per_unit": {"input": args.input_tokens, "output": args.output_tokens},
            "bedrock_usd_per_unit": usd_fine(per_unit),
            "breakeven_units_per_day": breakeven,
        }
    )
    if capacity is not None:
        comparison["units_per_day_per_instance"] = capacity
        comparison["capacity_basis"] = (
            {"requests_per_second": args.requests_per_second}
            if args.requests_per_second is not None
            else {
                "concurrency": args.concurrency,
                "throughput_per_user": args.throughput_per_user,
                "ttft_seconds": args.ttft_seconds,
            }
        )
    if capacity is not None and instance_day >= per_unit * capacity:
        comparison["cheaper"] = "per_token_at_every_volume"
        summary = (
            f"At the measured {measured_load(args)}, one {name} instance ({rate}) serves about "
            f"{units_text(capacity, args)} a day, fewer than the {units_text(breakeven, args)} a day at "
            f"which it would cost the same as Bedrock ({mix}), so at that load Bedrock per-token pricing "
            f"costs less at every volume. If one instance takes more load than was measured, compare again "
            f"with that measurement."
        )
    elif capacity is None:
        comparison["cheaper"] = {"below_breakeven": "per_token", "from_breakeven": "endpoint"}
        summary = (
            f"Below about {units_text(breakeven, args)} a day ({mix}), Bedrock per-token pricing costs "
            f"less; from there, one {name} endpoint ({rate}) costs less, if one instance can serve that, "
            f"which was not measured."
        )
    else:
        # Endpoint cost steps: k instances serve volumes (k - 1) x capacity + 1 to k x capacity, and
        # within step k the endpoint costs less above k x instance day / per-unit cost. It wins all
        # of step k when k x instance day < per-unit cost x ((k - 1) x capacity + 1), which holds for
        # every k above k_all - 1 once it holds, so from step k_all on the endpoint always wins; it
        # starts winning inside step k_all - 1.
        k_all = max(2, int(per_unit * (capacity - 1) / (per_unit * capacity - instance_day)) + 1)
        always_from = int((k_all - 1) * instance_day / per_unit) + 1
        comparison["endpoint_cheaper_from_units_per_day"] = always_from
        comparison["cheaper"] = {
            "below_breakeven": "per_token",
            "breakeven_to_capacity": "endpoint",
            "from_endpoint_cheaper_from": "endpoint",
        }
        summary = (
            f"Below about {units_text(breakeven, args)} a day ({mix}), Bedrock per-token pricing costs "
            f"less; from there one {name} endpoint ({rate} per instance) costs less. One instance serves "
            f"about {units_text(capacity, args)} a day at the measured {measured_load(args)}."
        )
        if k_all > 2:
            summary += (
                f" Past that, each added instance makes Bedrock per-token pricing cheaper again for a while; from about "
                f"{units_text(always_from, args)} a day the endpoint costs less at every volume."
            )
        else:
            summary += " Adding instances keeps the endpoint cheaper at every higher volume."
    comparison["summary"] = summary
    return comparison


def _csv(value):
    return [item.strip() for item in value.split(",") if item.strip()]


def _non_negative_int(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return number


def _positive_number(value):
    try:
        number = Decimal(value)
    except ArithmeticError:
        raise argparse.ArgumentTypeError("must be a number") from None
    if not number.is_finite() or not number > 0:
        raise argparse.ArgumentTypeError("must be a finite number more than zero")
    if number > MAX_MEASUREMENT:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_MEASUREMENT:,}")
    return value


def _benchmark(value):
    """One instance type's measured speed: TYPE=CONCURRENCY,THROUGHPUT_PER_USER,TTFT_SECONDS."""
    instance_type, equals, figures = value.partition("=")
    parts = figures.split(",")
    if not equals or not instance_type.strip() or len(parts) != 3:
        raise argparse.ArgumentTypeError(
            "must be TYPE=CONCURRENCY,THROUGHPUT_PER_USER,TTFT_SECONDS"
        )
    return instance_type.strip().lower(), (
        _positive_int(parts[0]),
        _positive_number(parts[1].strip()),
        _positive_number(parts[2].strip()),
    )


def _positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)

    bedrock = commands.add_parser("bedrock", help="price Bedrock models per token")
    bedrock.add_argument("--region", required=True)
    bedrock.add_argument("--model-id", required=True, type=_csv, dest="model_ids")
    bedrock.add_argument("--input-tokens", type=_non_negative_int)
    bedrock.add_argument("--output-tokens", type=_non_negative_int)
    bedrock.add_argument("--unit", default="request")
    bedrock.add_argument("--units-per-month", type=_non_negative_int)

    sagemaker = commands.add_parser("sagemaker", help="price SageMaker endpoint instances per hour")
    sagemaker.add_argument("--region", required=True)
    sagemaker.add_argument("--instance-types", required=True, type=_csv)
    sagemaker.add_argument("--hours-per-month", type=_positive_int, default=DEFAULT_HOURS_PER_MONTH)
    sagemaker.add_argument(
        "--benchmark",
        action="append",
        type=_benchmark,
        default=[],
        metavar="TYPE=CONCURRENCY,THROUGHPUT_PER_USER,TTFT_SECONDS",
    )
    sagemaker.add_argument("--input-tokens", type=_non_negative_int)
    sagemaker.add_argument("--output-tokens", type=_non_negative_int)
    sagemaker.add_argument("--unit", default="request")
    sagemaker.add_argument("--units-per-month", type=_positive_int)
    sagemaker.add_argument("--max-ttft-seconds", type=_positive_number)

    compare = commands.add_parser(
        "compare", help="compare one model per token and per instance-hour"
    )
    compare.add_argument("--region", required=True)
    compare.add_argument("--model-id", required=True)
    compare.add_argument("--instance-type", required=True)
    compare.add_argument("--input-tokens", required=True, type=_non_negative_int)
    compare.add_argument("--output-tokens", required=True, type=_non_negative_int)
    compare.add_argument("--unit", default="request")
    compare.add_argument("--concurrency", type=_positive_int)
    compare.add_argument("--throughput-per-user", type=_positive_number)
    compare.add_argument("--ttft-seconds", type=_positive_number)
    compare.add_argument("--requests-per-second", type=_positive_number)
    return parser


def run(args, client, names=None):
    """Return the result object for parsed arguments, a Price List client, and the PriceNames that
    names a Bedrock model the name table does not hold (None: the table only)."""
    result = {"region": args.region, "source": SOURCE}
    if args.command == "compare":
        measured = (args.concurrency, args.throughput_per_user, args.ttft_seconds)
        if args.requests_per_second is not None and any(value is not None for value in measured):
            raise ValueError(
                "--requests-per-second replaces --concurrency, --throughput-per-user, and --ttft-seconds"
            )
        if any(value is not None for value in measured) and None in measured:
            raise ValueError("--concurrency, --throughput-per-user, and --ttft-seconds go together")
        result["comparison"] = compare_routes(client, args, names)
        return result
    if args.command == "bedrock":
        if (
            args.units_per_month is not None
            and args.input_tokens is None
            and args.output_tokens is None
        ):
            raise ValueError("--units-per-month needs --input-tokens or --output-tokens")
        name_table = load_name_table()
        result["models"] = [
            price_bedrock_model(client, args.region, model_id, name_table, args, names)
            for model_id in args.model_ids
        ]
    else:
        args.benchmarks = dict(args.benchmark)
        listed = {instance_type.strip().lower() for instance_type in args.instance_types}
        if args.benchmarks and args.output_tokens is None:
            raise ValueError("--benchmark needs --output-tokens, the output tokens of one unit")
        if (
            args.units_per_month is not None or args.max_ttft_seconds is not None
        ) and not args.benchmarks:
            raise ValueError("--units-per-month and --max-ttft-seconds need --benchmark")
        unlisted = sorted(set(args.benchmarks) - listed)
        if unlisted:
            raise ValueError(
                f"--benchmark names instance types not in --instance-types: {', '.join(unlisted)}"
            )
        result["instance_types"] = [
            price_instance_type(client, args.region, instance_type, args)
            for instance_type in args.instance_types
        ]
        if args.benchmarks:
            result["unit"] = args.unit
            result["output_tokens_per_unit"] = args.output_tokens
            if args.input_tokens is not None:
                result["input_tokens_per_unit"] = args.input_tokens
            result["recommendation"] = size_instance_types(result["instance_types"], args)
    return result


def main(argv=None):
    """Run the CLI and print one JSON object."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        session = boto3.Session()
        client = make_client(session)
        result = run(args, client, PriceNames(session, client))
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (decimal.Overflow, decimal.InvalidOperation) as error:
        print(
            f"Error: a number passed is too large or too small to compute with ({type(error).__name__})",
            file=sys.stderr,
        )
        return 1
    except botocore.exceptions.ClientError as error:
        code = error.response["Error"]["Code"]
        message = error.response["Error"]["Message"]
        print(f"Error: AWS API call failed ({code}): {message}", file=sys.stderr)
        return 1
    except botocore.exceptions.NoCredentialsError:
        print(
            "Error: No AWS credentials found. Configure credentials via 'aws configure' "
            "or environment variables.",
            file=sys.stderr,
        )
        return 1
    except botocore.exceptions.EndpointConnectionError as error:
        print(f"Error: Could not connect to the Price List endpoint: {error}", file=sys.stderr)
        return 1
    except botocore.exceptions.BotoCoreError as error:
        print(f"Error: AWS call failed ({type(error).__name__}): {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
