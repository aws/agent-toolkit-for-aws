"""Discover the Amazon Bedrock text-generation models that the account can invoke.

Usage:
    python get_bedrock_candidates.py [region]

Arguments:
    region  Optional AWS region override (defaults to the boto3 session region)

Output:
    One JSON object with the keys region, candidates, and excluded. Each candidate
    carries invocation_id, model_id, model_name, provider, source, route,
    inference_profile_ids, input_modalities, output_modalities, streaming, and
    customizations_supported. Each excluded entry carries model_id and reason:
    not_active, not_text, not_text_generation, or no_invocation_route.

The script calls only the read-only ListFoundationModels and ListInferenceProfiles
APIs. It reports no fine_tunable field because fine-tuning in this skill runs on
SageMaker.
"""

import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Dict

import boto3
import botocore.exceptions

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

USAGE = "Usage: python get_bedrock_candidates.py [region]"
NO_REGION_ERROR = "Error: No AWS region configured. Pass a region or set AWS_DEFAULT_REGION."
SOURCE = "bedrock"
ON_DEMAND = "ON_DEMAND"
GLOBAL_PROFILE_PREFIX = "global."
# Bedrock names cross-region inference profiles by geography, not by region. The first region
# prefix that matches wins, so `us-gov-` stands before `us-`.
GEO_PROFILE_PREFIXES = (
    ("us-gov-", "us-gov."),
    ("us-", "us."),
    ("eu-", "eu."),
    ("ap-", "apac."),
    ("ca-", "ca."),
    ("sa-", "sa."),
)
# Rerank models report TEXT in and TEXT out but return scores, not generated text.
NON_GENERATION_MARKERS = ("rerank", "embed")


@dataclass
class BedrockCatalog:
    """The two read-only listings that candidate selection uses."""

    models: list
    profiles: list


@dataclass
class InvocationRoute:
    """The identifier and route that InvokeModel or Converse accepts for one model."""

    route: str
    invocation_id: str
    inference_profile_ids: list


class MissingOperationError(RuntimeError):
    """The installed boto3 has no operation that candidate selection calls."""


def list_foundation_models(bedrock):
    """Return every foundation model summary. ListFoundationModels has no pages."""
    return bedrock.list_foundation_models().get("modelSummaries", [])


def list_inference_profiles(bedrock):
    """Return every inference profile summary from every page."""
    # boto3 1.33.13, the last release for Python 3.7, has no such operation, and its
    # can_paginate() raises KeyError.
    if not hasattr(bedrock, "list_inference_profiles"):
        raise MissingOperationError(
            f"boto3 {boto3.__version__} has no Bedrock ListInferenceProfiles operation. "
            "Upgrade boto3 and botocore."
        )
    if bedrock.can_paginate("list_inference_profiles"):
        pages = bedrock.get_paginator("list_inference_profiles").paginate()
        return [profile for page in pages for profile in page.get("inferenceProfileSummaries", [])]

    profiles = []
    params: Dict[str, Any] = {}
    while True:
        response = bedrock.list_inference_profiles(**params)
        profiles.extend(response.get("inferenceProfileSummaries", []))
        next_token = response.get("nextToken")
        if not next_token:
            return profiles
        params = {"nextToken": next_token}


def list_catalog(bedrock):
    """Fetch the foundation models and the inference profiles of one region."""
    return BedrockCatalog(list_foundation_models(bedrock), list_inference_profiles(bedrock))


def supports_on_demand(model):
    """Return True when the bare model id works with InvokeModel."""
    return ON_DEMAND in model.get("inferenceTypesSupported", [])


def index_profiles_by_model(profiles):
    """Map each model id to the sorted ACTIVE SYSTEM_DEFINED profile ids that route to it."""
    profile_ids_by_model: Dict[Any, Any] = {}
    for profile in profiles:
        if profile.get("status") != "ACTIVE" or profile.get("type") != "SYSTEM_DEFINED":
            continue
        for routed_model in profile.get("models", []):
            model_id = routed_model.get("modelArn", "").rsplit("/", 1)[-1]
            profile_ids_by_model.setdefault(model_id, set()).add(profile["inferenceProfileId"])
    return {model_id: sorted(profile_ids) for model_id, profile_ids in profile_ids_by_model.items()}


def geo_profile_prefix(region):
    """Return the profile id prefix for the geography of the region, or None."""
    for region_prefix, profile_prefix in GEO_PROFILE_PREFIXES:
        if region.startswith(region_prefix):
            return profile_prefix
    return None


def choose_invocation_id(profile_ids, region):
    """Prefer the geographic profile, then the global profile, then the first sorted id."""
    for prefix in (geo_profile_prefix(region), GLOBAL_PROFILE_PREFIX):
        if not prefix:
            continue
        matches = [profile_id for profile_id in profile_ids if profile_id.startswith(prefix)]
        if matches:
            return matches[0]
    return profile_ids[0]


class RouteResolver:
    """Decide whether and how one region can invoke each foundation model."""

    def __init__(self, profiles, region):
        self.profile_ids_by_model = index_profiles_by_model(profiles)
        self.region = region

    def exclusion_reason(self, model):
        """Return why a model is not a candidate, or None for invocable text generation."""
        if model.get("modelLifecycle", {}).get("status") != "ACTIVE":
            return "not_active"
        text_in = "TEXT" in model.get("inputModalities", [])
        text_out = "TEXT" in model.get("outputModalities", [])
        if not (text_in and text_out):
            return "not_text"
        model_id = model.get("modelId", "")
        if any(marker in model_id.lower() for marker in NON_GENERATION_MARKERS):
            return "not_text_generation"
        if supports_on_demand(model) or model_id in self.profile_ids_by_model:
            return None
        return "no_invocation_route"

    def resolve(self, model):
        """Return the route for a model that exclusion_reason() kept."""
        model_id = model["modelId"]
        if supports_on_demand(model):
            return InvocationRoute("on_demand", model_id, [])
        profile_ids = self.profile_ids_by_model[model_id]
        return InvocationRoute(
            "inference_profile", choose_invocation_id(profile_ids, self.region), profile_ids
        )


def build_candidate(model, route):
    """Flatten one foundation model summary and its route into the output shape."""
    return {
        "invocation_id": route.invocation_id,
        "model_id": model["modelId"],
        "model_name": model.get("modelName", ""),
        "provider": model.get("providerName", ""),
        "source": SOURCE,
        "route": route.route,
        "inference_profile_ids": route.inference_profile_ids,
        "input_modalities": list(model.get("inputModalities", [])),
        "output_modalities": list(model.get("outputModalities", [])),
        "streaming": bool(model.get("responseStreamingSupported", False)),
        "customizations_supported": list(model.get("customizationsSupported", [])),
    }


def select_candidates(catalog, region):
    """Split foundation models into invocable text-generation candidates and excluded models.

    Args:
        catalog: The models and profiles that list_catalog() fetched from one region.
        region: The region that served the two calls. It selects the geographic profile.

    Returns:
        A dict with region, candidates sorted by provider, model name, and model id,
        and excluded sorted by model id.
    """
    resolver = RouteResolver(catalog.profiles, region)
    candidates = []
    excluded = []
    for model in catalog.models:
        reason = resolver.exclusion_reason(model)
        if reason:
            excluded.append({"model_id": model["modelId"], "reason": reason})
            continue
        candidates.append(build_candidate(model, resolver.resolve(model)))

    candidates.sort(
        key=lambda candidate: (
            candidate["provider"].lower(),
            candidate["model_name"].lower(),
            candidate["model_id"],
        )
    )
    excluded.sort(key=lambda entry: entry["model_id"])
    return {"region": region, "candidates": candidates, "excluded": excluded}


def main(argv=None):
    """Run the CLI and print the candidate catalog as one JSON object."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) > 1 or any(arg.startswith("-") for arg in args):
        print(USAGE, file=sys.stderr)
        return 1

    try:
        session = boto3.Session(region_name=args[0] if args else None)
        region = session.region_name
        if not region:
            print(NO_REGION_ERROR, file=sys.stderr)
            return 1
        result = select_candidates(list_catalog(session.client("bedrock")), region)
    except botocore.exceptions.ClientError as error:
        error_code = error.response["Error"]["Code"]
        error_msg = error.response["Error"]["Message"]
        print(f"Error: AWS API call failed ({error_code}): {error_msg}", file=sys.stderr)
        return 1
    except botocore.exceptions.NoCredentialsError:
        print(
            "Error: No AWS credentials found. Configure credentials via 'aws configure' "
            "or environment variables.",
            file=sys.stderr,
        )
        return 1
    except botocore.exceptions.EndpointConnectionError as error:
        print(f"Error: Could not connect to Bedrock endpoint: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
