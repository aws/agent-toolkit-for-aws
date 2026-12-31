"""
Lists the customization-capable models of a SageMaker Hub as JSON.

Usage:
    python get_model_names.py <hub-name> [region] [--with-license]
    python3 get_model_names.py <hub-name> [region] [--with-license]

Arguments:
    hub-name        Name of the SageMaker Hub to query (for example SageMakerPublicHub)
    region          Optional AWS region override (defaults to the boto3 session region)
    --with-license  Print the license and access fields of each model

Output:
    A JSON list of model names, sorted case-insensitively. The sort makes the list
    stable: the service returns pages in an order that changes between calls.

    With a SageMaker Python SDK release that searches hubs (`HubContent.search` in
    `sagemaker.core.hub_content`), SageMakerPublicHub comes from one server-side Search, `HubContent.search` with
    the `@capability:customization` keyword. Search indexes the public hub and no
    other, so another hub comes from the SDK hub catalog, `HubContent.refresh_cache`
    then `HubContent.get_all`, over its ModelReference and Model content, kept when
    `customization_supported` is true. A name present as the two types keeps its
    ModelReference, the type the SDK resolves first.

    Without that SDK (a release with no hub search, or a host python3 with boto3
    alone), the hub comes from boto3 through hub_api.py: ListHubContents over the
    content types of the hub, kept when the summary carries the
    `@capability:customization` keyword, and one DescribeHubContent read per kept
    model for --with-license. The public hub takes the same path when the
    installed botocore does not read the hub record of a Search result. The two
    paths print the same list.

    With --with-license, a JSON list of objects in the same order:
    {"name", "model_name", "license", "source_url", "model_access"}. model_name is the
    model's HubContentDisplayName, the name a reply shows, else its hub name. license comes from
    HubContentDocument.License and source_url from HubContentDocument.Url, the
    model's source page (not its license text), or null. model_access follows the
    document rule of hub_api.py: "subscription" when ListingId,
    ModelSubscriptionLink, or HostingModelPackageArn is set, "gated" when
    GatedBucket is true or HostingEulaUri is set, else "open". Every HubContent
    the SDK returns carries the document, so the flag costs no extra call there.

Errors:
    A failed Search, ListHubContents, or DescribeHubContent call prints one stderr
    line that names the API, hub, region, error code, and message, then the script
    exits 1 with no partial output.

Run the script with python, the sdk-getting-started environment, when
one exists. The host python3 with boto3 runs the boto3 path.
"""

import json
import logging
import os
import sys
from typing import Any, Dict

import boto3
import botocore.exceptions
import botocore.session

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hub_api import (  # noqa: E402
    HubApiError,
    HubRequest,
    describe_error,
    describe_hub_model,
    hub_client,
    list_hub_models,
    model_access_from_document,
    parse_hub_document,
)

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

try:
    from sagemaker.core import Attribution, set_attribution  # noqa: E402
    from sagemaker.core.hub_content import HubContentFilter  # noqa: E402
    from sagemaker.core.resources import HubContent  # noqa: E402
except ImportError:
    HubContent = None
    HubContentFilter = None


def route_logging_to_stderr():
    """Replace the root logger's handlers with one stderr handler. sagemaker.core installs a rich
    handler that writes to stdout, so a botocore `Found credentials` line lands before the JSON and
    a `json.load` of the redirected output fails. The JSON is the one thing stdout carries. The
    script calls this when it runs as a command, not at import: a process that imports the module
    owns the root logger."""
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(logging.StreamHandler(sys.stderr))


USAGE = "Usage: python get_model_names.py <hub-name> [region] [--with-license]"
WITH_LICENSE_FLAG = "--with-license"
PUBLIC_HUB = "SageMakerPublicHub"
CUSTOMIZATION_KEYWORD = "@capability:customization"
PRIVATE_HUB_CONTENT_TYPES = ("ModelReference", "Model")
PUBLIC_HUB_SDK_METHODS = ("search",)
PRIVATE_HUB_SDK_METHODS = ("refresh_cache", "get_all")
SAGEMAKER_SERVICE = "sagemaker"
SEARCH_RECORD_SHAPE = "SearchRecord"
HUB_SEARCH_RECORD_MEMBER = "HubContent"
HUB_API_ERRORS = (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError)


def hub_error(api, hub_name, region_name, cause):
    details = describe_error(cause)
    one_line_message = " ".join(str(details.message).split())
    return HubApiError(
        f"Error: {api} failed for hub {hub_name} in region {region_name}: {details.code}: {one_line_message}"
    )


def resolve_region(hub_name, region_name):
    """Return the region of the calls, or raise the client setup line when none is configured."""
    resolved = region_name or boto3.session.Session().region_name
    if not resolved:
        raise hub_error(
            "SageMaker client setup", hub_name, "default", botocore.exceptions.NoRegionError()
        )
    return resolved


def botocore_reads_hub_search():
    """Whether the installed botocore reads the hub record of a Search result. A botocore without
    the `HubContent` member of `SearchRecord` drops that record from each result, and the SDK
    search then returns no model with no error."""
    service_model = botocore.session.get_session().get_service_model(SAGEMAKER_SERVICE)
    if SEARCH_RECORD_SHAPE not in service_model.shape_names:
        return False
    return HUB_SEARCH_RECORD_MEMBER in service_model.shape_for(SEARCH_RECORD_SHAPE).members


def sdk_reads_hub(hub_name):
    """Whether the installed SageMaker Python SDK reads the hub itself: Search for the public hub, the
    hub catalog for another hub. For the public hub, a botocore that reads the hub record of a
    Search result is also necessary."""
    if HubContent is None or HubContentFilter is None:
        return False
    methods = PUBLIC_HUB_SDK_METHODS if hub_name == PUBLIC_HUB else PRIVATE_HUB_SDK_METHODS
    if not all(callable(getattr(HubContent, method, None)) for method in methods):
        return False
    return hub_name != PUBLIC_HUB or botocore_reads_hub_search()


def search_public_hub(hub_name, region_name):
    filters = [HubContentFilter.keyword(CUSTOMIZATION_KEYWORD)]
    try:
        return HubContent.search(
            hub_name, filters=filters, hub_content_type="Model", region=region_name
        )
    except HUB_API_ERRORS as error:
        raise hub_error("Search", hub_name, region_name, error) from error


def list_private_hub(hub_name, region_name):
    """Return one HubContent per name over the ModelReference and Model catalogs of the hub."""
    contents: Dict[Any, Any] = {}
    for hub_content_type in PRIVATE_HUB_CONTENT_TYPES:
        try:
            HubContent.refresh_cache(
                hub_name, hub_content_type=hub_content_type, region=region_name
            )
            listed = HubContent.get_all(hub_name, hub_content_type, region=region_name)
        except HUB_API_ERRORS as error:
            raise hub_error("ListHubContents", hub_name, region_name, error) from error
        for content in listed:
            if content.customization_supported:
                contents.setdefault(content.hub_content_name, content)
    return list(contents.values())


def customization_models(hub_name, region_name):
    """Return the customization-capable HubContent of the hub, sorted by name."""
    if hub_name == PUBLIC_HUB:
        contents = search_public_hub(hub_name, region_name)
    else:
        contents = list_private_hub(hub_name, region_name)
    return sorted(contents, key=lambda content: (content.hub_content_name or "").lower())


def license_entry(content):
    """Return the name, license, source_url, and model_access of one HubContent."""
    raw_document = content.hub_content_document
    document = (
        json.loads(raw_document) if isinstance(raw_document, str) and raw_document else raw_document
    )
    if not isinstance(document, dict) or not document:
        raise ValueError(
            f"HubContentDocument is missing from the Hub response for {content.hub_content_name}"
        )
    return {
        "name": content.hub_content_name,
        "model_name": getattr(content, "hub_content_display_name", None)
        or content.hub_content_name,
        "license": document.get("License"),
        "source_url": document.get("Url"),
        "model_access": model_access_from_document(document),
    }


def customization_summaries(client, request):
    """The ListHubContents summaries of the hub that carry the customization keyword, sorted by name."""
    summaries = [
        summary
        for summary in list_hub_models(client, request)
        if CUSTOMIZATION_KEYWORD in summary.get("HubContentSearchKeywords", [])
    ]
    return sorted(summaries, key=lambda summary: (summary.get("HubContentName") or "").lower())


def summary_license_entry(client, request, summary):
    """The license entry of one summary, from one DescribeHubContent read of its listed content type."""
    model_name = summary.get("HubContentName")
    model_request = HubRequest(
        request.hub_name, model_name, request.region_name, summary.get("HubContentType")
    )
    response = describe_hub_model(client, model_request)
    try:
        document = parse_hub_document(response)
    except ValueError as error:
        raise ValueError(f"{error} for {model_name}") from error
    return {
        "name": model_name,
        "model_name": summary.get("HubContentDisplayName")
        or response.get("HubContentDisplayName")
        or model_name,
        "license": document.get("License"),
        "source_url": document.get("Url"),
        "model_access": model_access_from_document(document),
    }


def get_model_names(hub_name, region_name=None):
    """Return the sorted customization-capable model names of a hub.

    Raises:
        HubApiError: no region is configured, or the Search or ListHubContents call failed.
    """
    region = resolve_region(hub_name, region_name)
    if sdk_reads_hub(hub_name):
        set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
        return [content.hub_content_name for content in customization_models(hub_name, region)]
    request = HubRequest(hub_name, region_name=region)
    client = hub_client(request)
    return [summary.get("HubContentName") for summary in customization_summaries(client, request)]


def get_model_licenses(hub_name, region_name=None):
    """Return the sorted customization-capable models with license and access fields.

    Raises:
        HubApiError: no region is configured, or a Search, ListHubContents, or DescribeHubContent call failed.
        ValueError: a returned model carries no Hub document.
    """
    region = resolve_region(hub_name, region_name)
    if sdk_reads_hub(hub_name):
        set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
        return [license_entry(content) for content in customization_models(hub_name, region)]
    request = HubRequest(hub_name, region_name=region)
    client = hub_client(request)
    return [
        summary_license_entry(client, request, summary)
        for summary in customization_summaries(client, request)
    ]


def main(argv):
    """Run the CLI with the arguments after the script name."""
    args = [arg for arg in argv if arg != WITH_LICENSE_FLAG]
    with_license = len(args) != len(argv)

    if not args:
        print(USAGE, file=sys.stderr)
        sys.exit(1)

    hub_name = args[0]
    region_name = args[1] if len(args) > 1 else None
    fetch = get_model_licenses if with_license else get_model_names

    try:
        results = fetch(hub_name, region_name)
    except HubApiError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(results))


if __name__ == "__main__":
    route_logging_to_stderr()
    main(sys.argv[1:])
