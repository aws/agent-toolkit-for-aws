"""Read on-demand prices from the AWS Price List Query API.

The pricing scripts next to this module import it. It calls only the read-only
`pricing:GetProducts` operation. The Price List Query API is served from
us-east-1, eu-central-1, and ap-south-1 in the commercial partition (and
cn-northwest-1 in China, which is not used); AWS GovCloud has no endpoint and its
prices are published in the commercial Price List. Any endpoint returns the prices
of every region, so the client always uses PRICING_ENDPOINT_REGION and a
`regionCode` filter selects the region whose prices are read.

Prices are reported exactly as the Price List publishes them: the USD amount as
its published decimal string, with the unit it is published in (`1K tokens`,
`1M tokens`, `Hrs`, `Hours`, `seconds`, ...). Nothing here converts a published
price to another unit; only `per_1k_tokens` and the estimates of the calling
scripts do that, with exact decimals.

The Price List Query API has no SageMaker Python SDK support, so this module uses
boto3.
"""

import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, List

PRICING_ENDPOINT_REGION = "us-east-1"
SOURCE = "AWS Price List Query API (pricing:GetProducts)"
# Tokens per published unit, for the estimates only.
TOKENS_PER_UNIT = {"1K tokens": 1_000, "1k tokens": 1_000, "1M tokens": 1_000_000}
CENT = Decimal("0.01")
# Per-request costs keep enough digits that a small request is not shown as zero.
FINE = Decimal("0.00000001")


def make_client(session):
    """Return a Price List client on the endpoint region, whatever region the session uses."""
    return session.client("pricing", region_name=PRICING_ENDPOINT_REGION)


def term_filters(**fields):
    """Build GetProducts TERM_MATCH filters from attribute=value keyword arguments."""
    return [
        {"Type": "TERM_MATCH", "Field": field, "Value": value}
        for field, value in fields.items()
        if value is not None
    ]


def parse_product(price_item):
    """Flatten one GetProducts PriceList entry into attributes and on-demand prices.

    Args:
        price_item: One element of the response's PriceList: a JSON string, or the
            already-decoded dict.

    Returns:
        A dict with sku, attributes, and prices. Each price carries `usd` (the
        published decimal string), `unit`, and `description`. Reserved and other
        non-on-demand terms are dropped.
    """
    product = json.loads(price_item) if isinstance(price_item, str) else price_item
    prices = []
    for term in product.get("terms", {}).get("OnDemand", {}).values():
        for dimension in term.get("priceDimensions", {}).values():
            usd = dimension.get("pricePerUnit", {}).get("USD")
            if usd is None:
                continue
            prices.append(
                {
                    "usd": str(usd),
                    "unit": dimension.get("unit", ""),
                    "description": dimension.get("description", ""),
                }
            )
    return {
        "sku": product.get("product", {}).get("sku", ""),
        "attributes": product.get("product", {}).get("attributes", {}),
        "prices": prices,
    }


def get_products(client, service_code, filters):
    """Return every product that matches all filters, from every page, parsed."""
    products: List[Any] = []
    paginator = client.get_paginator("get_products")
    for page in paginator.paginate(ServiceCode=service_code, Filters=filters):
        products.extend(parse_product(item) for item in page.get("PriceList", []))
    return products


def published(price):
    """Return a price as reported: its published USD string and unit."""
    return {"usd": price["usd"], "unit": price["unit"]}


def is_token_price(price):
    """Return True when the published unit is a number of tokens."""
    return price["unit"] in TOKENS_PER_UNIT


def cost_for_tokens(tokens, price):
    """Return the exact cost of a token count at a published token price, or None.

    None when the token count or the price is missing, or the price is not per tokens.
    The result is unrounded; round it once, with usd_cents or usd_fine, where it is reported.
    """
    if tokens is None or price is None or not is_token_price(price):
        return None
    return Decimal(tokens) * Decimal(price["usd"]) / TOKENS_PER_UNIT[price["unit"]]


def exact(value):
    """Return a number as an exact Decimal, through its decimal representation."""
    if isinstance(value, Decimal):
        return value
    return Decimal(value if isinstance(value, str) else repr(value))


def usd_cents(value):
    """Round a money total half-up to whole cents, as a decimal string ("3.41")."""
    return format(exact(value).quantize(CENT, rounding=ROUND_HALF_UP), "f")


def usd_fine(value):
    """Round a per-request cost half-up to 8 decimal places, as a decimal string.

    Trailing zeros are dropped ("0.00000049", "0.001548"), and the string is never
    in scientific notation.
    """
    rounded = exact(value).quantize(FINE, rounding=ROUND_HALF_UP)
    return format(rounded.normalize(), "f") if rounded else "0"
