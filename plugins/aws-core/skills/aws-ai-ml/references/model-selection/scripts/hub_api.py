"""Shared SageMaker Hub client, error line, and access rule for the skill scripts.

The scripts that import this module run on the host python3 (3.7 on Amazon Linux 2) with
boto3, so a user without the SageMaker Python SDK environment can read the catalog. The SDK scripts read
the hub through sagemaker.core.resources.HubContent: get_model_names.py imports the access rule
and the error line from here, and finetuning-technique/scripts/get_recipes.py carries its own copy
of the error line (test_hub_api.py holds the two equal).
"""

import json
import os
from dataclasses import dataclass, replace
from typing import NamedTuple, Optional

import boto3
import botocore.config
import botocore.exceptions

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

PUBLIC_HUB = "SageMakerPublicHub"
HUB_CONTENT_TYPES = ("ModelReference", "Model")
SUBSCRIPTION_FIELDS = ("ListingId", "ModelSubscriptionLink", "HostingModelPackageArn")
GATED_FIELDS = ("GatedBucket", "HostingEulaUri")
MARKETPLACE_KEYWORD_PREFIX = "@marketplace-version"
MODEL_ACCESS_KEYWORDS = (
    ("@model-access:gated", "gated"),
    ("@model-access:open", "open"),
    ("@model-access:open weight", "open"),
)
NOT_FOUND_CODE = "ResourceNotFound"
RETRY_CONFIG = botocore.config.Config(retries={"mode": "adaptive", "max_attempts": 10})
HUB_API_ERRORS = (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError)


@dataclass(frozen=True)
class HubRequest:
    hub_name: str
    model_name: Optional[str] = None
    region_name: Optional[str] = None
    content_type: Optional[str] = None
    model_version: Optional[str] = None


class ErrorDetails(NamedTuple):
    code: str
    message: str


class HubApiError(RuntimeError):
    """One failed Hub call. str(error) is the stderr line."""


def describe_error(error):
    if isinstance(error, botocore.exceptions.ClientError):
        details = error.response.get("Error", {})
        return ErrorDetails(details.get("Code", "Unknown"), details.get("Message", str(error)))
    if isinstance(error, botocore.exceptions.NoCredentialsError):
        hint = "Configure credentials with 'aws configure' or environment variables."
        return ErrorDetails(type(error).__name__, f"{error}. {hint}")
    code = "InvalidResponse" if isinstance(error, ValueError) else type(error).__name__
    return ErrorDetails(code, str(error))


def hub_scope(request):
    scope = f"hub {request.hub_name} in region {request.region_name or 'default'}"
    if request.model_name is None:
        return scope
    model = f"model {request.model_name}"
    if request.model_version is not None:
        model += f" version {request.model_version}"
    return f"{model} in {scope}"


def hub_error(operation, request, cause):
    details = describe_error(cause)
    one_line_message = " ".join(str(details.message).split())
    return HubApiError(
        f"Error: {operation} failed for {hub_scope(request)}: {details.code}: {one_line_message}"
    )


def hub_client(request):
    try:
        return boto3.client("sagemaker", region_name=request.region_name, config=RETRY_CONFIG)
    except botocore.exceptions.BotoCoreError as error:
        raise hub_error("SageMaker client setup", request, error) from error


def list_hub_contents(client, request):
    request = replace(request, region_name=client.meta.region_name)
    summaries = []
    next_token = None
    while True:
        query = {
            "HubName": request.hub_name,
            "HubContentType": request.content_type,
            "MaxResults": 100,
        }
        if next_token:
            query["NextToken"] = next_token
        try:
            response = client.list_hub_contents(**query)
        except HUB_API_ERRORS as error:
            raise hub_error("ListHubContents", request, error) from error
        summaries.extend(response.get("HubContentSummaries", []))
        next_token = response.get("NextToken")
        if not next_token:
            return summaries


def list_hub_models(client, request):
    """Return one summary for each HubContentName, listed with the content types of the hub.

    A name with the two types keeps its ModelReference summary, the type the SDK resolves first.
    The public hub stores Model content alone, so it gets one List pass.
    """
    summaries: dict = {}
    for content_type in content_types_for_hub(request):
        for summary in list_hub_contents(client, replace(request, content_type=content_type)):
            typed_summary = {
                **summary,
                "HubContentType": summary.get("HubContentType", content_type),
            }
            summaries.setdefault(summary.get("HubContentName"), typed_summary)
    return list(summaries.values())


def content_types_for_hub(request):
    """The content types a List or Describe call tries, in order: the request's own type, `Model`
    alone for the public hub, else ModelReference then Model."""
    if request.content_type is not None:
        return (request.content_type,)
    if request.hub_name == PUBLIC_HUB:
        return ("Model",)
    return HUB_CONTENT_TYPES


def is_not_found(error):
    if not isinstance(error, botocore.exceptions.ClientError):
        return False
    return error.response.get("Error", {}).get("Code") == NOT_FOUND_CODE


def describe_hub_model(client, request):
    """Describe the model with each content type of the hub until one exists.

    Only ResourceNotFound continues to the next type. A different failure stops the script.
    """
    request = replace(request, region_name=client.meta.region_name)
    content_types = content_types_for_hub(request)
    for index, content_type in enumerate(content_types):
        try:
            query = {
                "HubName": request.hub_name,
                "HubContentType": content_type,
                "HubContentName": request.model_name,
            }
            if request.model_version is not None:
                query["HubContentVersion"] = request.model_version
            return client.describe_hub_content(**query)
        except HUB_API_ERRORS as error:
            if index + 1 < len(content_types) and is_not_found(error):
                continue
            raise hub_error("DescribeHubContent", request, error) from error


def parse_hub_document(response):
    raw_document = response.get("HubContentDocument")
    if not isinstance(raw_document, str) or not raw_document:
        raise ValueError("HubContentDocument is missing from the Hub response")
    document = json.loads(raw_document)
    if not isinstance(document, dict) or not document:
        raise ValueError("HubContentDocument is not a non-empty object")
    return document


def model_access_from_document(document):
    """Return subscription, gated, or open for a HubContentDocument.

    The gate reads the two fields of JumpStartModelSpecs.is_gated_model() in sagemaker-core
    (sagemaker.core.jumpstart.types), which has no subscription result.
    """
    if any(document.get(field) for field in SUBSCRIPTION_FIELDS):
        return "subscription"
    if any(document.get(field) for field in GATED_FIELDS):
        return "gated"
    return "open"


def model_access_from_keywords(keywords):
    """Return subscription, gated, open, or unknown from the search keywords of a summary."""
    if any(keyword.startswith(MARKETPLACE_KEYWORD_PREFIX) for keyword in keywords):
        return "subscription"
    for keyword, access in MODEL_ACCESS_KEYWORDS:
        if keyword in keywords:
            return access
    return "unknown"
