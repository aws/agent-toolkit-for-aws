"""Read live model metadata from a SageMaker Hub.

Usage:
    python3 get_model_details.py <hub-name> <model-name> [region] [model-version]

The shared Hub client, error line, and access rule live in hub_api.py next to this script.
"""

import json
import os
import re
import sys
from dataclasses import replace
from typing import NamedTuple

import botocore.exceptions
import botocore.loaders
import botocore.regions

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from get_deployable_models import normalize_hub_content  # noqa: E402
from hub_api import (  # noqa: E402
    HubApiError,
    HubRequest,
    describe_hub_model,
    hub_client,
    hub_error,
    model_access_from_document,
    parse_hub_document,
)

COMPONENT_FIELDS = (
    "DefaultInferenceInstanceType",
    "SupportedInferenceInstanceTypes",
    "DefaultPayloads",
)
S3_URI_PREFIX = "s3://"
# A Hub document has no field for the endpoint mode. A model for an asynchronous endpoint
# says so in a demo notebook title ("Deploy (Async)") or names the asynchronous API in its model card.
ASYNC_NOTEBOOK_TITLE = re.compile(r"\basync(?:hronous)?\b", re.IGNORECASE)
ASYNC_MODEL_CARD_API = re.compile(
    r"\b(?:AsyncInferenceConfig|invoke_endpoint_async|InvokeEndpointAsync)\b"
)


class HubLocation(NamedTuple):
    region_name: str
    dns_suffix: str


def _hub_location(client):
    # The same botocore endpoint resolver and get_partition_dns_suffix() call that the SDK
    # get_eula_url() (sagemaker.core.jumpstart.utils) makes through its session component.
    resolver = botocore.regions.EndpointResolver(
        botocore.loaders.create_loader().load_data("endpoints")
    )
    return HubLocation(
        client.meta.region_name, resolver.get_partition_dns_suffix(client.meta.partition)
    )


def _deep_merge(base, override):
    # The SDK deep_override_dict() (sagemaker.core.common_utils) flattens the two objects and
    # unflattens the union: nested objects merge key by key, and every other value replaces.
    merged = dict(base)
    for key, value in override.items():
        if value and isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _eula_url(document, location):
    # The SDK get_eula_url() (sagemaker.core.jumpstart.utils) builds the same https URL from
    # HostingEulaUri. A Marketplace listing names its terms in HostingEulaExternalLink instead.
    uri = document.get("HostingEulaUri")
    if not uri:
        # An empty HostingEulaUri is no EULA text, the same as the access rule reads it.
        return document.get("HostingEulaExternalLink")
    if (
        not isinstance(uri, str)
        or not uri.startswith(S3_URI_PREFIX)
        or "/" not in uri[len(S3_URI_PREFIX) :]
    ):
        raise ValueError("HostingEulaUri is not an S3 object URI")
    bucket, key = uri[len(S3_URI_PREFIX) :].split("/", 1)
    return f"https://{bucket}.s3.{location.region_name}.{location.dns_suffix}/{key}"


def _model_id(response):
    if response["HubContentType"] == "Model":
        return response["HubContentName"]
    public_arn = response.get("SageMakerPublicHubContentArn")
    if not isinstance(public_arn, str):
        raise ValueError("SageMakerPublicHubContentArn is missing for the ModelReference")
    match = re.fullmatch(
        r"arn:[^:]+:sagemaker:[^:]+:aws:hub-content/SageMakerPublicHub/Model/([^/]+)/[^/]+",
        public_arn,
    )
    if match is None:
        raise ValueError("SageMakerPublicHubContentArn is not a public model ARN")
    return match.group(1)


def _example_payload(document):
    # A `$s3` body names a notebook file that the caller cannot get, and the deploy
    # template rejects an empty body. The function returns the first payload whose
    # body is neither.
    payloads = document.get("DefaultPayloads")
    if not payloads:
        return None
    if not isinstance(payloads, dict):
        raise ValueError("DefaultPayloads is not an object")
    for name, payload in payloads.items():
        if not isinstance(payload, dict):
            raise ValueError(f"DefaultPayloads[{name}] is not an object")
        content_type = payload.get("ContentType")
        if content_type is not None and not isinstance(content_type, str):
            raise ValueError(f"DefaultPayloads[{name}].ContentType is not a string")
        body = payload.get("Body")
        custom_attributes = payload.get("CustomAttributes")
        if custom_attributes is not None and not isinstance(custom_attributes, str):
            raise ValueError(f"DefaultPayloads[{name}].CustomAttributes is not a string")
        if content_type and body and "$s3" not in json.dumps(body):
            example = {"content_type": content_type, "body": body}
            # The container routes on this header (for example `route=/v1/videos/sync`), so a
            # request without it goes to the wrong route.
            if custom_attributes:
                example["custom_attributes"] = custom_attributes
            return example
    return None


def _has_async_demo_notebook(document):
    # The endpoint mode is a hint, and this script is also the license read and the deploy-config
    # read. Thus a notebook list of an unknown shape gives no hint, and it does not stop the read
    # of the other fields.
    notebooks = document.get("NotebookLocations")
    demo_notebooks = notebooks.get("DemoNotebooks") if isinstance(notebooks, dict) else None
    if not isinstance(demo_notebooks, list):
        return False
    titles = [notebook.get("Title") for notebook in demo_notebooks if isinstance(notebook, dict)]
    return any(isinstance(title, str) and ASYNC_NOTEBOOK_TITLE.search(title) for title in titles)


def _model_card_names_async_api(response):
    model_card = response.get("HubContentMarkdown")
    return isinstance(model_card, str) and ASYNC_MODEL_CARD_API.search(model_card) is not None


def _inference_configs(document):
    # Each config names components. A component overrides the top-level fields in list
    # sequence, the way the SDK resolved_config (types.py) does: nested objects merge key by key.
    configurations = document.get("InferenceConfigs") or {}
    components = document.get("InferenceConfigComponents") or {}
    if not isinstance(configurations, dict) or not isinstance(components, dict):
        raise ValueError("InferenceConfigs and InferenceConfigComponents must be objects")
    results = {}
    for name, configuration in configurations.items():
        if not isinstance(configuration, dict):
            raise ValueError(f"InferenceConfigs[{name}] is not an object")
        component_names = configuration.get("ComponentNames")
        if not isinstance(component_names, list) or not component_names:
            raise ValueError(f"InferenceConfigs[{name}].ComponentNames is missing")
        resolved = {field: document.get(field) for field in COMPONENT_FIELDS}
        for component_name in component_names:
            component = components.get(component_name)
            if not isinstance(component, dict):
                raise ValueError(f"InferenceConfigComponents[{component_name}] is missing")
            resolved = _deep_merge(resolved, component)
        results[name] = {
            "default_instance_type": resolved.get("DefaultInferenceInstanceType"),
            "supported_instance_types": resolved.get("SupportedInferenceInstanceTypes"),
            "example_payload": _example_payload(resolved),
            "benchmark_metrics": configuration.get("BenchmarkMetrics"),
        }
    return results


def _config_rankings(document):
    rankings = document.get("InferenceConfigRankings")
    if not rankings:
        return None
    if not isinstance(rankings, dict):
        raise ValueError("InferenceConfigRankings is not an object")
    overall = rankings.get("overall")
    if not overall:
        return None
    if not isinstance(overall, dict):
        raise ValueError("InferenceConfigRankings.overall is not an object")
    names = overall.get("Rankings")
    if names is not None and not isinstance(names, list):
        raise ValueError("InferenceConfigRankings.overall.Rankings is not an array")
    return names


def _recommendation_job_types(service_model):
    """The instance types an AI Recommendation Job accepts, from the SDK's own SageMaker service model,
    or None when that SDK has no AI Recommendation Job."""
    if "CreateAIRecommendationJob" not in service_model.operation_names:
        return None
    spec = service_model.operation_model("CreateAIRecommendationJob").input_shape.members.get(
        "ComputeSpec"
    )
    types = spec.members.get("InstanceTypes") if spec is not None else None
    return list(types.member.enum) if types is not None else None


def _parse_details(response, location, job_types=None):
    for field in ("HubName", "HubContentName", "HubContentType", "HubContentVersion"):
        if not isinstance(response.get(field), str) or not response[field]:
            raise ValueError(f"{field} is missing from the Hub response")
    if response["HubContentType"] not in ("Model", "ModelReference"):
        raise ValueError("HubContentType is not Model or ModelReference")
    document = parse_hub_document(response)
    configurations = _inference_configs(document)
    rankings = _config_rankings(document)
    example_payload = _example_payload(document)
    # The top-level payloads take priority. The top-ranked config the document holds supplies
    # the request when the document has none, or when every top-level payload names a `$s3`
    # file. A ranking that names no config of the document supplies nothing.
    ranked = [
        configurations[name]
        for name in rankings or sorted(configurations)
        if name in configurations
    ]
    if example_payload is None and ranked:
        example_payload = ranked[0]["example_payload"]
    # The keyword list is capped, so a model can lose its modality keywords; the search
    # normalizer merges them with the document's modality fields, as Step 2 of the search does.
    search_record = normalize_hub_content(response)
    return {
        "hub_name": response["HubName"],
        "hub_content_name": response["HubContentName"],
        "hub_content_type": response["HubContentType"],
        "model_id": _model_id(response),
        "model_version": response["HubContentVersion"],
        "region": location.region_name,
        "support_status": response.get("SupportStatus"),
        "model_access": model_access_from_document(document),
        "gated_bucket": bool(document.get("GatedBucket")),
        "hosting_eula_uri": document.get("HostingEulaUri"),
        "eula_url": _eula_url(document, location),
        "listing_id": document.get("ListingId"),
        "model_subscription_link": document.get("ModelSubscriptionLink"),
        "license": document.get("License"),
        "source_url": document.get("Url"),
        "provider": document.get("Provider"),
        "task": document.get("Task"),
        "input_modalities": search_record.get("input_modalities", []),
        "output_modalities": search_record.get("output_modalities", []),
        "default_instance_type": document.get("DefaultInferenceInstanceType"),
        "supported_instance_types": document.get("SupportedInferenceInstanceTypes"),
        "inference_configs": configurations,
        "recommendation_job_instance_types": (
            None
            if job_types is None
            else [
                instance_type
                for instance_type in dict.fromkeys(
                    (document.get("SupportedInferenceInstanceTypes") or [])
                    + [
                        t
                        for config in configurations.values()
                        for t in config.get("supported_instance_types") or []
                    ]
                )
                if instance_type in job_types
            ]
        ),
        "config_rankings": rankings,
        "example_payload": example_payload,
        "async_inference_recommended": _has_async_demo_notebook(document)
        or _model_card_names_async_api(response),
    }


def get_model_details(request, client=None):
    """Return the selected Hub record or raise HubApiError."""
    if client is None:
        client = hub_client(request)
    request = replace(request, region_name=client.meta.region_name)
    response = describe_hub_model(client, request)
    try:
        return _parse_details(
            response, _hub_location(client), _recommendation_job_types(client.meta.service_model)
        )
    except (ValueError, botocore.exceptions.BotoCoreError) as error:
        raise hub_error("DescribeHubContent", request, error) from error


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) not in (2, 3, 4):
        print(
            "Usage: python3 get_model_details.py <hub-name> <model-name> [region] [model-version]",
            file=sys.stderr,
        )
        return 1
    request = HubRequest(
        hub_name=arguments[0],
        model_name=arguments[1],
        region_name=arguments[2] if len(arguments) >= 3 else None,
        model_version=arguments[3] if len(arguments) == 4 else None,
    )
    try:
        result = get_model_details(request)
    except HubApiError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
