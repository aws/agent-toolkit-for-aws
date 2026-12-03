"""
Lists the supported fine-tuning techniques of one SageMaker Hub model as JSON.

Usage:
    python get_recipes.py <model-name> <hub-name>

Output:
    A sorted JSON list drawn from sft, dpo, rlvr, and rlaif: the techniques of the
    model's FineTuning recipes. The hub names a recipe in two places, the
    @recipe:finetuning_* search keywords and the RecipeCollection of the Hub
    document. A SageMaker Python SDK with HubContent.fine_tuning_techniques reads
    the two itself. With another SDK release, the script reads them from the
    record that HubContent.get returns, and prints the same list.

    The script reads SageMakerPublicHub content as Model. For another hub it
    reads ModelReference first, then Model when the reference does not exist
    (the SageMaker SDK order).

Errors:
    A missing argument prints the usage line to stderr, and the script exits 1.
    A Python without the SageMaker Python SDK prints one `Error:` line that names
    the sdk-getting-started environment, and the script exits 1.
    A failed DescribeHubContent call prints one stderr line that names the API,
    model, hub, region, error code, and message, then the script exits 1. Any
    other failure prints one `Error: <message>` line and exits 1 as well.

Run the script with python in the sdk-getting-started environment: the
SageMaker Python SDK installed there runs on Python 3.10 or later.
"""

import json
import logging
import os
import sys

import boto3
import botocore.exceptions

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

try:
    from sagemaker.core import Attribution, set_attribution  # noqa: E402
    from sagemaker.core.resources import HubContent  # noqa: E402
except ImportError:
    HubContent = None


def route_logging_to_stderr():
    """Replace the root logger's handlers with one stderr handler. Some SageMaker Python SDK releases
    install a handler that writes to stdout. A botocore `Found credentials` line then lands before
    the JSON, and the caller cannot parse the output. The JSON is the one thing stdout carries. The
    script calls this when it runs as a command, not at import: a process that imports the module
    owns the root logger."""
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(logging.StreamHandler(sys.stderr))


USAGE = "Usage: python get_recipes.py <model-name> <hub-name>"
PUBLIC_HUB_NAME = "SageMakerPublicHub"
PUBLIC_HUB_CONTENT_TYPES = ("Model",)
PRIVATE_HUB_CONTENT_TYPES = ("ModelReference", "Model")
NOT_FOUND_CODE = "ResourceNotFound"
SUPPORTED_TECHNIQUES = frozenset({"sft", "dpo", "rlvr", "rlaif"})
SDK_NOT_INSTALLED = (
    "the SageMaker Python SDK is not installed in this Python. "
    "Activate sdk-getting-started, then run the script with python in that environment."
)
FINE_TUNING_RECIPE_KEYWORD = "@recipe:finetuning_"
FINE_TUNING_RECIPE_TYPE = "finetuning"
RECIPE_COLLECTION_FIELD = "RecipeCollection"
HUB_API_ERRORS = (botocore.exceptions.ClientError, botocore.exceptions.BotoCoreError)


class HubApiError(Exception):
    """One failed Hub API call. str(error) is the stderr line."""

    def __init__(self, api, scope, cause):
        code, message = describe_error(cause)
        one_line_message = " ".join(str(message).split())
        super().__init__(f"Error: {api} failed for {scope}: {code}: {one_line_message}")


def describe_error(error):
    """Return the (code, message) pair of an error."""
    if isinstance(error, botocore.exceptions.ClientError):
        details = error.response.get("Error", {})
        return details.get("Code", "Unknown"), details.get("Message", str(error))
    if isinstance(error, botocore.exceptions.NoCredentialsError):
        hint = "Configure credentials with 'aws configure' or environment variables."
        return type(error).__name__, f"{error}. {hint}"
    return type(error).__name__, str(error)


def content_types_for_hub(hub_name):
    """Return the content types to read, in the SageMaker SDK order."""
    if hub_name == PUBLIC_HUB_NAME:
        return PUBLIC_HUB_CONTENT_TYPES
    return PRIVATE_HUB_CONTENT_TYPES


def is_not_found(error):
    """Return True when the error is a ResourceNotFound ClientError."""
    if not isinstance(error, botocore.exceptions.ClientError):
        return False
    return error.response.get("Error", {}).get("Code") == NOT_FOUND_CODE


def read_hub_model(hub_name, model_name, region_name):
    """Return the HubContent of the model, read with each content type of the hub until one exists."""
    scope = f"model {model_name} in hub {hub_name} in region {region_name}"
    remaining_types = list(content_types_for_hub(hub_name))
    while remaining_types:
        hub_content_type = remaining_types.pop(0)
        try:
            return HubContent.get(
                hub_name=hub_name,
                hub_content_type=hub_content_type,
                hub_content_name=model_name,
                region=region_name,
            )
        except HUB_API_ERRORS as error:
            if remaining_types and is_not_found(error):
                continue
            raise HubApiError("DescribeHubContent", scope, error) from error


def keyword_techniques(keywords):
    """Return the techniques of the `@recipe:finetuning_<technique>[_<strategy>]` search keywords."""
    if not isinstance(keywords, (list, tuple)):
        return set()
    techniques = set()
    for keyword in keywords:
        if not isinstance(keyword, str) or not keyword.lower().startswith(
            FINE_TUNING_RECIPE_KEYWORD
        ):
            continue
        technique = keyword[len(FINE_TUNING_RECIPE_KEYWORD) :].lower().split("_", 1)[0]
        if technique:
            techniques.add(technique)
    return techniques


def parse_hub_document(document):
    """Return the Hub document as a dict, or an empty dict when the record carries no readable document."""
    if isinstance(document, dict):
        return document
    if not isinstance(document, str) or not document:
        return {}
    try:
        parsed_document = json.loads(document)
    except ValueError:
        return {}
    return parsed_document if isinstance(parsed_document, dict) else {}


def document_techniques(document):
    """Return the techniques of the FineTuning entries of the `RecipeCollection` of a Hub document."""
    recipes = parse_hub_document(document).get(RECIPE_COLLECTION_FIELD)
    if not isinstance(recipes, list):
        return set()
    techniques = set()
    for recipe in recipes:
        if not isinstance(recipe, dict):
            continue
        recipe_type = recipe.get("Type") or recipe.get("RecipeType")
        technique = recipe.get("CustomizationTechnique")
        if technique and str(recipe_type).lower() == FINE_TUNING_RECIPE_TYPE:
            techniques.add(str(technique).lower())
    return techniques


def fine_tuning_techniques(content):
    """Return the techniques of the FineTuning recipes of one HubContent.

    A SageMaker Python SDK that reads hub recipes answers through
    `HubContent.fine_tuning_techniques`. Another SDK release returns the record alone, and the
    script reads the two places where the hub names a recipe. The hub writes 50 search keywords at
    most, so the document can hold a recipe that no keyword names.
    """
    sdk_reader = getattr(content, "fine_tuning_techniques", None)
    if callable(sdk_reader):
        return {str(technique).lower() for technique in sdk_reader()}
    keywords = getattr(content, "hub_content_search_keywords", None)
    document = getattr(content, "hub_content_document", None)
    return keyword_techniques(keywords) | document_techniques(document)


def get_recipes(model_name, hub_name):
    """Return the supported fine-tuning techniques of one hub model.

    Raises:
        RuntimeError: this Python has no SageMaker Python SDK.
        HubApiError: no region is configured, or DescribeHubContent failed for every content type of the hub.
    """
    if HubContent is None:
        raise RuntimeError(SDK_NOT_INSTALLED)
    region_name = boto3.session.Session().region_name
    if not region_name:
        raise HubApiError(
            "SageMaker client setup",
            f"hub {hub_name} in region default",
            botocore.exceptions.NoRegionError(),
        )
    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    content = read_hub_model(hub_name, model_name, region_name)
    return sorted(SUPPORTED_TECHNIQUES & fine_tuning_techniques(content))


def main(argv):
    """Run the CLI with the arguments after the script name."""
    if len(argv) < 2:
        print(USAGE, file=sys.stderr)
        sys.exit(1)

    try:
        techniques = get_recipes(argv[0], argv[1])
    except HubApiError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(techniques))


if __name__ == "__main__":
    route_logging_to_stderr()
    main(sys.argv[1:])
