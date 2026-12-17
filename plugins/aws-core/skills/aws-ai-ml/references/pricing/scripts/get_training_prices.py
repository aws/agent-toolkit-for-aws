"""Price SageMaker serverless model customization for one JumpStart model in one region.

Usage:
    python get_training_prices.py --region <region> --model-id <hub model id>
        [--technique SFT|DPO|RLVR|RLAIF] [--peft LORA|FULLRANK]
        [--dataset-tokens <n> --epochs <n>] [--training-hours <n>]
        [--eval-input-tokens <n>] [--eval-output-tokens <n>]
        [--generation-input-tokens <n>] [--generation-output-tokens <n>] [--contextual]

--model-id is the SageMaker Hub model id (HubContentName), the same id the
Price List carries as `modelname`. --technique and --peft narrow fine_tuning to
one recipe.

Billing follows the Price List unit of each SKU:
  * SFT and DPO bill per training token, which is the dataset's tokens times
    the epochs. With --dataset-tokens and --epochs, each per-token entry gets an
    estimate.
  * RLVR and RLAIF bill per hour of the training job. With --training-hours,
    each per-hour entry gets an estimate.
  * Evaluation bills per input and output token; data generation the same,
    with one rate for contextual and one for non-contextual generation.
  * Multi-turn RFT bills per token for each of its Prefill, Sample, and Train
    token types.

Every rate is reported exactly as the Price List publishes it, as
{"usd": "<published decimal string>", "unit": "<published unit>"}, for example
{"usd": "0.5000000000", "unit": "1M tokens"} or {"usd": "80.0000000000", "unit":
"Hours"}. Nothing converts a rate to another unit. Estimates are computed from
those exact values and rounded once, half-up: fine-tuning to the cent, and
evaluation and data generation to 8 decimal places so a small job does not show as 0.

Output:
    One JSON object with region, model_id, source, status, fine_tuning,
    evaluation, multi_turn_rft, and data_generation. status describes the model in
    the region, whatever --technique and --peft select: `priced` when the Price
    List has a fine-tuning price for it, and `not_priced_in_region` when it has
    none. fine_tuning is empty when the filter matches no priced recipe.
    data_generation is priced per region, not per model.

Calls only the read-only pricing:GetProducts API, on the us-east-1 Price List
endpoint, whatever --region is. Exits 0 when it printed a result, 1 on an AWS
error, and 2 when argparse rejects an argument. A number that is too large for
an estimate also gives exit 1.
"""

import argparse
import decimal
import json
import math
import os
import sys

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

SERVICE_CODE = "AmazonSageMaker"
FINE_TUNING = "ServerlessTraining:FineTuning"
EVALUATION = "ServerlessTraining:Evaluation"
DATA_GENERATION = "ServerlessTraining:DataGeneration"
MULTI_TURN_PREFIX = "MultiTurnRFT:"
TECHNIQUES = ("SFT", "DPO", "RLVR", "RLAIF")
PEFT_TYPES = ("LORA", "FULLRANK")
HOUR_UNITS = ("Hrs", "Hours")


def single_rate(product):
    """Return (billing, published rate) for a product's on-demand price, or (None, None).

    billing is `per_token` or `per_hour`, read from the published unit.
    """
    for price in product["prices"]:
        if is_token_price(price):
            return "per_token", published(price)
        if price["unit"] in HOUR_UNITS:
            return "per_hour", published(price)
    return None, None


def fine_tuning_entries(products, args):
    """Build one entry per technique and PEFT type that the Price List prices."""
    entries = []
    for product in products:
        attributes = product["attributes"]
        if attributes.get("component") != FINE_TUNING:
            continue
        technique, peft = attributes.get("technique"), attributes.get("pefttype")
        if (args.technique and technique != args.technique) or (args.peft and peft != args.peft):
            continue
        billing, rate = single_rate(product)
        if billing is None:
            continue
        entry = {"technique": technique, "peft": peft, "billing": billing, "rate": rate}
        add_fine_tuning_estimate(entry, args)
        entries.append(entry)
    entries.sort(
        key=lambda e: (
            TECHNIQUES.index(e["technique"]) if e["technique"] in TECHNIQUES else 99,
            e["peft"] or "",
        )
    )
    return entries


def add_fine_tuning_estimate(entry, args):
    """Attach the job cost at the requested dataset size or duration, when given."""
    if entry["billing"] == "per_token" and args.dataset_tokens is not None:
        billed = args.dataset_tokens * args.epochs
        entry["estimate"] = {
            "dataset_tokens": args.dataset_tokens,
            "epochs": args.epochs,
            "billed_tokens": billed,
            "usd": usd_cents(cost_for_tokens(billed, entry["rate"])),
        }
    elif entry["billing"] == "per_hour" and args.training_hours is not None:
        entry["estimate"] = {
            "training_hours": args.training_hours,
            "usd": usd_cents(exact(args.training_hours) * exact(entry["rate"]["usd"])),
        }


def token_pair(products, component, **match):
    """Return {input, output} published token rates for products of one component, or None."""
    pair = {}
    for product in products:
        attributes = product["attributes"]
        if attributes.get("component") != component:
            continue
        if any(attributes.get(field) != value for field, value in match.items()):
            continue
        token_type = (attributes.get("tokentype") or "").lower()
        billing, rate = single_rate(product)
        if billing == "per_token" and token_type in ("input", "output"):
            pair[token_type] = rate
    return pair or None


def pair_estimate(pair, input_tokens, output_tokens):
    """Return the cost of input and output tokens at a rate pair, or None when nothing was asked."""
    if pair is None or (input_tokens is None and output_tokens is None):
        return None
    total = 0
    for tokens, field in ((input_tokens, "input"), (output_tokens, "output")):
        if not tokens:
            continue
        cost = cost_for_tokens(tokens, pair.get(field))
        if cost is None:
            return {"usd": None, "missing_rate": field}
        total += cost
    # 8 decimal places, as for a Bedrock request: a small job would round to 0 at the cent.
    return {"input_tokens": input_tokens, "output_tokens": output_tokens, "usd": usd_fine(total)}


def multi_turn_entries(products):
    """List the multi-turn RFT token rates by stage, PEFT type, and token type."""
    entries = []
    for product in products:
        attributes = product["attributes"]
        component = attributes.get("component", "")
        if not component.startswith(MULTI_TURN_PREFIX):
            continue
        billing, rate = single_rate(product)
        if billing != "per_token":
            continue
        entries.append(
            {
                "stage": component[len(MULTI_TURN_PREFIX) :],
                "peft": attributes.get("pefttype"),
                "token_type": attributes.get("tokentype"),
                "rate": rate,
            }
        )
    entries.sort(key=lambda e: (e["stage"], e["peft"] or "", e["token_type"] or ""))
    return entries


def run(args, pricing):
    """Return the result object for parsed arguments and a Price List client."""
    model_products = get_products(
        pricing, SERVICE_CODE, term_filters(regionCode=args.region, modelname=args.model_id)
    )
    generation_products = get_products(
        pricing, SERVICE_CODE, term_filters(regionCode=args.region, component=DATA_GENERATION)
    )

    evaluation = token_pair(model_products, EVALUATION)
    if evaluation is not None:
        cost = pair_estimate(evaluation, args.eval_input_tokens, args.eval_output_tokens)
        if cost:
            evaluation["estimate"] = cost

    generation = {}
    for technique, key in (("Contextual", "contextual"), ("NonContextual", "non_contextual")):
        pair = token_pair(generation_products, DATA_GENERATION, datagenerationtechniques=technique)
        if pair is not None:
            generation[key] = pair
    chosen = generation.get("contextual" if args.contextual else "non_contextual")
    cost = pair_estimate(chosen, args.generation_input_tokens, args.generation_output_tokens)
    if cost:
        chosen["estimate"] = cost  # type: ignore[index]

    fine_tuning = fine_tuning_entries(model_products, args)
    multi_turn = multi_turn_entries(model_products)
    # The status describes the model in the region, not the --technique/--peft filter.
    has_fine_tuning = any(p["attributes"].get("component") == FINE_TUNING for p in model_products)
    status = "priced" if has_fine_tuning else "not_priced_in_region"
    return {
        "region": args.region,
        "model_id": args.model_id,
        "source": SOURCE,
        "status": status,
        "fine_tuning": fine_tuning,
        "evaluation": evaluation,
        "multi_turn_rft": multi_turn,
        "data_generation": generation or None,
    }


def _non_negative_int(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return number


def _positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _positive_float(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a finite number more than zero")
    return number


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--region", required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--technique", type=str.upper, choices=TECHNIQUES)
    parser.add_argument("--peft", type=str.upper, choices=PEFT_TYPES)
    parser.add_argument("--dataset-tokens", type=_non_negative_int)
    parser.add_argument("--epochs", type=_positive_int)
    parser.add_argument("--training-hours", type=_positive_float)
    parser.add_argument("--eval-input-tokens", type=_non_negative_int)
    parser.add_argument("--eval-output-tokens", type=_non_negative_int)
    parser.add_argument("--generation-input-tokens", type=_non_negative_int)
    parser.add_argument("--generation-output-tokens", type=_non_negative_int)
    parser.add_argument(
        "--contextual",
        action="store_true",
        help="estimate data generation grounded in context documents",
    )
    return parser


def main(argv=None):
    """Run the CLI and print one JSON object."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.dataset_tokens is None) != (args.epochs is None):
        parser.error("--dataset-tokens and --epochs go together")
    try:
        result = run(args, make_client(boto3.Session()))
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
        print(f"Error: Could not connect to an AWS endpoint: {error}", file=sys.stderr)
        return 1
    except botocore.exceptions.BotoCoreError as error:
        print(f"Error: AWS call failed ({type(error).__name__}): {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
