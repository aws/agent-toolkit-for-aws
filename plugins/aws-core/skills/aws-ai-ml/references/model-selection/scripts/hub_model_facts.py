"""Read the Hub document facts that the shortlist shows for one JumpStart model.

Usage (as a module of get_catalog.py and build_shortlist_table.py):
    facts = read_model_facts(sm_client, hub_name, model_id, version)
    facts = document_facts(search_record)

The facts object:
    customization_techniques  The document's `SupportedCustomizationTechniques` array, or
                              null when the document has no such field.
    quality_benchmarks        The document's top-level `QualityBenchmarks` object, or null
                              when the document has no such field. Each benchmark id maps to
                              records of Value, Source, Metric, Unit, and MeasuredAt.
    hostable                  True when the document names an inference instance type
                              (`SupportedInferenceInstanceTypes` or
                              `DefaultInferenceInstanceType`) or a `HostingArtifactUri`, so a
                              SageMaker endpoint can serve the model as-is. False when it names
                              none: a customization-only record, which a SageMaker recipe
                              fine-tunes and another service serves.
                              Null when the read failed.
    default_inference_instance_type
                              The document's `DefaultInferenceInstanceType`, or null.
    hosting_benchmarks        The measured serving speed of the model per instance type, from
                              the `BenchmarkMetrics` of the document's `InferenceConfigs`:
                              {instance type: {workload: {"config", "concurrency",
                              "throughput_tokens_per_second_per_user", "ttft_seconds"}}}. The
                              workload is the config name's first word or `max_context`
                              (generate, interact, modify, summarize, max_context), the kind
                              of request the config was measured on. A config whose name names
                              no workload (a serving stack such as `lmi` or `tgi`, `all_purpose`,
                              or a bare optimization such as `lowest_cost`) is filed under
                              `general`: the hub measured it without naming the kind of
                              request. Throughput is output
                              tokens per second for each of `concurrency` users, and
                              ttft_seconds the time to the first token, both P50, as the SDK
                              labels them. When configs of one workload measure the same
                              instance differently, the slower one (the lower throughput) is kept, except that a
                              throughput under 1 token per second is passed over when the same
                              instance and workload has one of 1 or more: the hub publishes such
                              near-zero values next to normal ones for the same instance. A zero
                              throughput or time to the first token is not a measurement and is left
                              out. Null when the document has
                              no InferenceConfigs; an empty object when none is measured.
    read_error                The one-line error of a failed DescribeHubContent call, or null.

`hostable(facts)` returns the `hostable` fact. build_shortlist_table.py offers the SageMaker
hosting option of a model only when it is true.

`fine_tunable(facts)` is true when `customization_techniques` holds a technique, false when
the array is empty, and null when the field is absent or the read failed. No search keyword
and no recipe name stands in for the field in this value. For a null record,
build_shortlist_table.py names the hub's recipe keywords in the last-column entry, and the
record's `fine_tunable` decides whether the entry exists. The public hub leaves the field
out of a document with no fine-tuning
technique, so a public hub model answers true or null, and false appears only when a hub
publishes an empty list.

`document_facts(record)` reads the same facts from a record that already carries the
`HubContentDocument`, such as a Search(Resource="HubContent") result, with no call.

`RETRY_CONFIG` is the client configuration of the one-read-per-model calls: adaptive retries,
10 attempts, the same values as the shared Hub client of the list scripts. get_catalog.py runs
those calls at the same time on one client for each model whose document Search did not
supply. The client tries a throttled DescribeHubContent call again before it becomes a
`read_error`. Adaptive mode also lowers the send rate of every thread of that client after a
throttled call.

Dependencies: boto3 and botocore, which the SageMaker Python SDK installs.
"""

import json
from typing import Any, Dict

import botocore.config
import botocore.exceptions

CUSTOMIZATION_FIELD = "SupportedCustomizationTechniques"
RETRY_CONFIG = botocore.config.Config(retries={"mode": "adaptive", "max_attempts": 10})
QUALITY_FIELD = "QualityBenchmarks"
HOSTING_FIELDS = (
    "SupportedInferenceInstanceTypes",
    "DefaultInferenceInstanceType",
    "HostingArtifactUri",
)
WORKLOADS = ("max_context", "generate", "interact", "modify", "summarize")
# The workload key of a config whose name names none of WORKLOADS (lmi, tgi, all_purpose, lowest_cost).
GENERAL_WORKLOAD = "general"
# A throughput below this is passed over when the same instance and workload has one at or above it.
NEAR_ZERO_THROUGHPUT = 1
MODEL_CONTENT_TYPE = "Model"
DOCUMENT_ERRORS = (
    botocore.exceptions.ClientError,
    botocore.exceptions.ConnectionError,
    botocore.exceptions.HTTPClientError,
    botocore.exceptions.NoCredentialsError,
    botocore.exceptions.PartialCredentialsError,
    botocore.exceptions.CredentialRetrievalError,
    botocore.exceptions.SSOError,
    botocore.exceptions.TokenRetrievalError,
)


def describe_error(error):
    """The one-line text of a failed DescribeHubContent call."""
    if isinstance(error, botocore.exceptions.ClientError):
        details = error.response.get("Error", {})
        return f"DescribeHubContent failed ({details.get('Code', 'Unknown')}): {details.get('Message', '')}"
    return f"DescribeHubContent failed ({type(error).__name__}): {error}"


def parse_document(response):
    """The `HubContentDocument` of a DescribeHubContent response or a Search record as an object."""
    document = response.get("HubContentDocument")
    if isinstance(document, str):
        document = json.loads(document)
    if not isinstance(document, dict):
        raise ValueError("HubContentDocument is not a JSON object")
    return document


def validated_facts(techniques, benchmarks, hostable=None):
    """The facts object of the Hub field values, after a shape check of each."""
    if techniques is not None and (
        not isinstance(techniques, list) or not all(isinstance(item, str) for item in techniques)
    ):
        raise ValueError(f"{CUSTOMIZATION_FIELD} is not an array of strings")
    if benchmarks is not None and not isinstance(benchmarks, dict):
        raise ValueError(f"{QUALITY_FIELD} is not an object")
    if hostable is not None and not isinstance(hostable, bool):
        raise ValueError("hostable is not a boolean")
    return {
        "customization_techniques": techniques,
        "quality_benchmarks": benchmarks,
        "hostable": hostable,
        "read_error": None,
    }


def document_hostable(document):
    """Whether the document names an inference instance type or a hosting artifact."""
    return any(document.get(field) for field in HOSTING_FIELDS)


def config_workload(config_name):
    """The workload a config was measured on, from its name, or None for an unknown name."""
    for workload in WORKLOADS:
        if config_name == workload or config_name.startswith(workload + "_"):
            return workload
    return None


def hosting_benchmarks(document):
    """The `hosting_benchmarks` fact of a document; see the module docstring."""
    configs = document.get("InferenceConfigs")
    if not isinstance(configs, dict):
        return None
    found: Dict[Any, Any] = {}
    for config_name, config in sorted(configs.items()):
        workload = config_workload(config_name) or GENERAL_WORKLOAD
        metrics_by_type = config.get("BenchmarkMetrics") if isinstance(config, dict) else None
        if not isinstance(metrics_by_type, dict):
            continue
        for instance_type, metrics in metrics_by_type.items():
            values = {}
            for metric in metrics if isinstance(metrics, list) else []:
                if not isinstance(metric, dict):
                    continue
                name, unit = metric.get("Name"), metric.get("Unit")
                if (name, unit) in (("throughput", "tokens/sec"), ("latency", "sec")):
                    values[name] = (metric.get("Value"), metric.get("Concurrency"))
            if "throughput" not in values or "latency" not in values:
                continue
            (throughput, concurrency), (latency, _) = values["throughput"], values["latency"]
            try:
                if float(throughput) <= 0 or int(concurrency) < 1:  # type: ignore[arg-type]
                    continue
                entry = {
                    "config": config_name,
                    "concurrency": int(concurrency),  # type: ignore[arg-type]
                    "throughput_tokens_per_second_per_user": str(throughput),
                    "ttft_seconds": str(latency),
                }
                if float(latency) <= 0:  # type: ignore[arg-type]
                    continue
            except (TypeError, ValueError):
                continue
            found.setdefault(instance_type, {}).setdefault(workload, []).append(entry)
    measured: Dict[Any, Any] = {}
    for instance_type, workloads in found.items():
        for workload, entries in workloads.items():

            def speed(entry):
                return float(entry["throughput_tokens_per_second_per_user"])

            usable = [entry for entry in entries if speed(entry) >= NEAR_ZERO_THROUGHPUT] or entries
            measured.setdefault(instance_type, {})[workload] = min(usable, key=speed)
    return measured


def model_facts(document):
    """The facts object of one parsed Hub document."""
    facts = validated_facts(
        document.get(CUSTOMIZATION_FIELD), document.get(QUALITY_FIELD), document_hostable(document)
    )
    default_type = document.get("DefaultInferenceInstanceType")
    facts["default_inference_instance_type"] = (
        default_type if isinstance(default_type, str) else None
    )
    facts["hosting_benchmarks"] = hosting_benchmarks(document)
    return facts


def failed_facts(error_text):
    """The facts object of a model whose document could not be read."""
    return {
        "customization_techniques": None,
        "quality_benchmarks": None,
        "hostable": None,
        "default_inference_instance_type": None,
        "hosting_benchmarks": None,
        "read_error": error_text,
    }


def document_facts(record):
    """The facts object of a record that carries its `HubContentDocument`, with no call.

    An unreadable document gives `failed_facts`, the way an unreadable DescribeHubContent
    response does, so the caller keeps the record.
    """
    try:
        return model_facts(parse_document(record))
    except ValueError as error:
        return failed_facts(f"Search returned an unreadable document: {error}")


def read_model_facts(sm_client, hub_name, model_id, version):
    """The facts object of `read_model_document`, for a caller that needs the two fields only."""
    return read_model_document(sm_client, hub_name, model_id, version)[1]


def read_model_document(sm_client, hub_name, model_id, version):
    """One DescribeHubContent read of the listed version, as `(document_text, facts)`.

    `document_text` is the response's `HubContentDocument` string, for a caller that reads
    other document fields (get_catalog.py normalizes a keyword-capped model from it), or None
    when the call failed or the document was not a JSON object. `facts` is the facts object; a
    failed call or an unreadable document gives `failed_facts`, so the caller keeps the record
    and the user sees why the Hub fields are unknown.
    """
    arguments = {
        "HubName": hub_name,
        "HubContentType": MODEL_CONTENT_TYPE,
        "HubContentName": model_id,
    }
    if version:
        arguments["HubContentVersion"] = version
    try:
        response = sm_client.describe_hub_content(**arguments)
        facts = model_facts(parse_document(response))
    except DOCUMENT_ERRORS as error:
        return None, failed_facts(describe_error(error))
    except ValueError as error:
        return None, failed_facts(f"DescribeHubContent returned an unreadable document: {error}")
    return response.get("HubContentDocument"), facts


def fine_tunable(facts):
    """The Hub answer to fine-tunability: true, false, or null for no field."""
    techniques = facts.get("customization_techniques")
    if techniques is None:
        return None
    return len(techniques) > 0


def hostable(facts):
    """Whether a SageMaker endpoint can serve the model as-is: true, false, or null for no read."""
    return facts.get("hostable")
