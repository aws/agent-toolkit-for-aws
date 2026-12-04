#!/usr/bin/env python3
"""Inspect one tokenizer_config.json without exposing its chat template.

Only a `missing` result consults the optional fallbacks: a standalone
chat_template.jinja, then the hosting configuration in a HubContentDocument.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

EXIT_CODES = {
    "present": 0,
    "missing": 1,
    "malformed": 1,
    "unreadable": 2,
    "container_formatted": 3,
}

# Container settings that format chat requests without the artifact's template.
# The HF tokenizer modes still read the artifact's template, so they do not count.
# SGLang has no native-encoder tokenizer mode, so only its chat template counts.
TOKENIZER_MODE_ENV = ("SM_VLLM_TOKENIZER_MODE", "OPTION_TOKENIZER_MODE")
CHAT_TEMPLATE_ENV = ("SM_VLLM_CHAT_TEMPLATE", "SM_SGLANG_CHAT_TEMPLATE")
HF_TOKENIZER_MODES = {"auto", "hf", "slow"}


def _result(status, source, reason, template_sha256=None, container_signal=None):
    result = {"status": status, "source": source, "reason": reason}
    if template_sha256:
        result["template_sha256"] = template_sha256
    if container_signal:
        result["container_signal"] = container_signal
    return result


def _template_strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for item in value.values() if isinstance(item, str)]
    if isinstance(value, list):
        templates = []
        for item in value:
            if isinstance(item, str):
                templates.append(item)
            elif isinstance(item, dict) and isinstance(item.get("template"), str):
                templates.append(item["template"])
        return templates
    return None


def _digest(templates):
    canonical = json.dumps(templates, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def inspect_bytes(data, source):
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _result("malformed", source, "invalid-json")

    if not isinstance(document, dict):
        return _result("malformed", source, "config-is-not-an-object")

    value = document.get("chat_template")
    templates = _template_strings(value)
    if templates is None:
        if value is None:
            return _result("missing", source, "chat-template-not-found")
        return _result("malformed", source, "unsupported-chat-template-shape")

    non_empty = [template for template in templates if template.strip()]
    if not non_empty:
        return _result("missing", source, "chat-template-empty")

    return _result("present", source, "chat-template-present", _digest(non_empty))


def inspect_template_file_bytes(data, source):
    """A standalone chat_template.jinja: present when it holds non-blank text."""
    try:
        template = data.decode("utf-8")
    except UnicodeDecodeError:
        return _result("malformed", source, "template-file-not-utf8")
    if not template.strip():
        return _result("missing", source, "template-file-empty")
    return _result("present", source, "template-file-present", _digest([template]))


def _variant_env_maps(variants):
    entries = variants.get("Variants") if isinstance(variants, dict) else None
    if not isinstance(entries, dict):
        return
    for variant in entries.values():
        properties = variant.get("Properties") if isinstance(variant, dict) else None
        env = properties.get("EnvironmentVariables") if isinstance(properties, dict) else None
        if isinstance(env, dict):
            yield env


def _env_maps(document):
    """Every environment-variable map the document's hosting configuration sets."""
    yield from _variant_env_maps(document.get("HostingInstanceTypeVariants"))
    components = document.get("InferenceConfigComponents")
    if isinstance(components, dict):
        for component in components.values():
            if isinstance(component, dict):
                yield from _variant_env_maps(component.get("HostingInstanceTypeVariants"))
    defaults = {}
    for item in document.get("InferenceEnvironmentVariables") or []:
        if isinstance(item, dict) and isinstance(item.get("Name"), str):
            defaults[item["Name"]] = item.get("Default")
    yield defaults


def container_signal(document):
    """The first container setting that formats chat requests, or None.

    A tokenizer mode is reported with its value; a chat template only by name,
    so the template text is never printed.
    """
    signals = set()
    for env in _env_maps(document):
        for name in TOKENIZER_MODE_ENV:
            value = env.get(name)
            if isinstance(value, str) and value.strip().lower() not in HF_TOKENIZER_MODES | {""}:
                signals.add(f"{name}={value.strip()}")
        for name in CHAT_TEMPLATE_ENV:
            value = env.get(name)
            if isinstance(value, str) and value.strip():
                signals.add(name)
    return min(signals) if signals else None


def load_hub_document(path):
    """A local HubContentDocument, or a DescribeHubContent response that holds one."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(document, dict) and isinstance(document.get("HubContentDocument"), str):
        document = json.loads(document["HubContentDocument"])
    if not isinstance(document, dict):
        raise ValueError("hub document is not an object")
    return document


def _read_s3(uri):
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    parsed = urlparse(uri)
    if not parsed.netloc or not parsed.path.lstrip("/"):
        raise ValueError("S3 URI must include a bucket and object key")
    try:
        response = boto3.client("s3").get_object(
            Bucket=parsed.netloc,
            Key=parsed.path.lstrip("/"),
        )
        return response["Body"].read()
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "ClientError")
        raise OSError(code) from error
    except BotoCoreError as error:
        raise OSError(type(error).__name__) from error


def read_bytes(source):
    if source.startswith("s3://"):
        return _read_s3(source)
    return Path(source).read_bytes()


def inspect_source(source):
    try:
        data = read_bytes(source)
    except (OSError, ValueError) as error:
        reason = str(error) or type(error).__name__
        return _result("unreadable", source, reason)
    return inspect_bytes(data, source)


def inspect_with_fallbacks(config, template_file=None, hub_document=None):
    """The config result, upgraded only from `missing` by a fallback that passes.

    A fallback that cannot be read, or finds nothing, leaves the config result.
    """
    result = inspect_source(config)
    if result["status"] != "missing":
        return result
    if template_file:
        try:
            found = inspect_template_file_bytes(read_bytes(template_file), template_file)
        except (OSError, ValueError):
            found = None
        if found and found["status"] == "present":
            return found
    if hub_document:
        try:
            signal = container_signal(load_hub_document(hub_document))
        except (OSError, ValueError):
            signal = None
        if signal:
            return _result(
                "container_formatted",
                hub_document,
                "container-formats-chat",
                container_signal=signal,
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        required=True,
        help="Local path or exact s3:// URI for tokenizer_config.json",
    )
    parser.add_argument(
        "--template-file",
        help="Local path or exact s3:// URI for chat_template.jinja, read only when "
        "the config has no template",
    )
    parser.add_argument(
        "--hub-document",
        help="Local JSON file with the model's HubContentDocument, read only when "
        "no template was found",
    )
    args = parser.parse_args()
    result = inspect_with_fallbacks(args.config, args.template_file, args.hub_document)
    print(json.dumps(result, sort_keys=True))
    return EXIT_CODES[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
