"""Check whether a training job the agent did not launch can continue in the agent (references/onboard-external-training-job.md).

Usage:
    python3 training-jobs/scripts/onboard_external_training_job_check_readiness.py --region <region> \
        (--training-job-name <name> | --model-s3-uri <s3://...> --base-model <hub-model-id>) \
        [--project-id <id>] [--domain-arn <arn>] [--user-profile-arn <arn>] [--account-id <id>] \
        [--technique SFT|DPO|RLVR|RLAIF|<other>] [--peft LORA|FULLRANK] \
        [--max-sample-bytes <n>] [--mlflow-app-arn <arn> | --no-mlflow-app]

The base model, technique and PEFT type come from the job's tags, its hyperparameters
(model_name_or_path, customization_technique, peft, lora_rank, ...), its JumpStart model channel and,
for a 1P recipe, the recipe (training_config.yaml in the output, else the job's recipe channel). A model package already registered for the job fills what they lack
(Containers[0].BaseModel and the customization_technique and peft metadata; the package is found by
the trainingJobArn in its metadata, or through the lineage of the job's trial component). A Hugging
Face ID is mapped to the SageMakerPublicHub model whose @huggingface-id keyword it is. --base-model,
--technique and --peft carry the customer's answers when none of these names them; re-run the check
with them after an "ask". --mlflow-app-arn and --no-mlflow-app carry the customer's answer to the
mlflow_run "ask" (was an MLflow app associated with the job?).

Read-only. It never downloads, unpacks or scans a whole model object: it reads job and package metadata,
lists the output prefix, and reads small objects or object headers with ranged GetObject calls of
at most --max-sample-bytes (default 1 MiB). A file larger than the cap is reported, not read.

Prints one JSON object:
  source    the job (or S3 output) it checked, its output prefix and compression, and for a job that
            did not complete its status and failure_reason
  found     base_model, technique, peft and recipe_family, each {"value", "source"}; value is null
            when neither the job's metadata nor its model package names it
  weights   the weights directory it found: merged, root or adapter, and its file names
  package   an existing model package for this job, or null
  checks    one entry per requirement an incoming job must meet for register, evaluate and deploy:
            {"row", "status", "detail"}; status is "ok", "fix" (the agent can fix it after the
            customer confirms), "ask" (the agent needs an answer from the customer) or "notify"
            (the agent cannot fix it and tells the customer what must be true and which later steps
            may not work)
  stops     the notify rows that make a later step impossible with the agent's own tooling, each
            {"row", "steps"} with steps from "register", "evaluate", "deploy" and "metrics"
            (training metrics in Experiments)
  ready     true when every check is ok
Exits 0 whenever it printed a result, 2 on bad arguments, 3 when the job cannot be read.
"""

import argparse
import json
import re
import struct
import sys
from typing import Optional

DEFAULT_MAX_SAMPLE_BYTES = 1024 * 1024
MAX_KEYS = 1000
PROJECT_TAG = "sagemaker:project-id"
DOMAIN_TAG = "sagemaker:domain-arn"
USER_PROFILE_TAG = "sagemaker:user-profile-arn"
MODEL_ID_TAG = "sagemaker-studio:jumpstart-model-id"
TECHNIQUE_TAG = "sagemaker:customization-technique"
TECHNIQUES = ("SFT", "DPO", "RLVR", "RLAIF")
JUMPSTART_CACHE = re.compile(
    r"^s3://jumpstart-(?:private-)?cache-[a-z0-9-]+/[^/]+/(?P<model>[^/]+)/"
)
TOKENIZER_FILES = ("tokenizer.json", "tokenizer_config.json", "tokenizer.model")
# Hyperparameter keys read, in order, for the base model, the technique and the PEFT type.
# model_name_or_path is the key the agent passes to BYOC jobs for the base model.
HP_BASE_MODEL = ("model_name_or_path", "base_model", "model_id", "hub_model_id")
HP_TECHNIQUE = ("customization_technique", "technique")
HP_PEFT = ("peft", "lora_rank", "use_lora")


class SampleTooLarge(Exception):
    pass


class Sampler:
    """The only path to object bytes: HeadObject, then one ranged GetObject under the cap."""

    def __init__(self, s3, max_bytes):
        self.s3 = s3
        self.max_bytes = max_bytes

    def size(self, bucket, key):
        return self.s3.head_object(Bucket=bucket, Key=key)["ContentLength"]

    def read(self, bucket, key, start, length):
        if length <= 0:
            return b""
        if length > self.max_bytes:
            raise SampleTooLarge(
                f"{key}: {length} bytes is over the {self.max_bytes}-byte sample cap"
            )
        end = start + length - 1
        body = self.s3.get_object(Bucket=bucket, Key=key, Range=f"bytes={start}-{end}")["Body"]
        return body.read()

    def read_small(self, bucket, key):
        return self.read(bucket, key, 0, self.size(bucket, key))

    def safetensors_header(self, bucket, key):
        raw = self.read(bucket, key, 0, 8)
        if len(raw) < 8:
            raise ValueError(f"{key}: shorter than a safetensors header")
        (length,) = struct.unpack("<Q", raw)
        return json.loads(self.read(bucket, key, 8, length))


def split_s3(uri):
    m = re.match(r"^s3://([^/]+)/?(.*)$", uri or "")
    if not m:
        raise ValueError(f"not an s3:// URI: {uri!r}")
    return m.group(1), m.group(2)


WEIGHT_DIRS = ("", "checkpoints/hf_merged/", "checkpoints/hf/")


# GetBucketLocation returns legacy values for two regions: no constraint for us-east-1, "EU" for eu-west-1.
_LEGACY_BUCKET_LOCATIONS = {None: "us-east-1", "": "us-east-1", "EU": "eu-west-1"}


def bucket_region(constraint):
    """The region name for a GetBucketLocation ``LocationConstraint``."""
    return _LEGACY_BUCKET_LOCATIONS.get(constraint, constraint)


def list_keys(s3, bucket, prefix):
    """One level of each directory the check needs, never the whole output (checkpoints can hold
    thousands of files)."""
    files, truncated = {}, False
    for sub in WEIGHT_DIRS:
        resp = s3.list_objects_v2(
            Bucket=bucket, Prefix=prefix + sub, Delimiter="/", MaxKeys=MAX_KEYS
        )
        for o in resp.get("Contents", []):
            files[o["Key"][len(prefix) :]] = o["Size"]
        truncated = truncated or bool(resp.get("IsTruncated"))
    return files, truncated


def find_weights(files):
    """Pick the weights directory: merged checkpoint first, then the prefix root, then an adapter."""
    for kind, sub in (
        ("merged", "checkpoints/hf_merged/"),
        ("root", ""),
        ("adapter", "checkpoints/hf/"),
    ):
        names = {k[len(sub) :] for k in files if k.startswith(sub) and "/" not in k[len(sub) :]}
        if kind == "adapter" and "adapter_config.json" in names:
            return {"kind": kind, "dir": sub, "files": sorted(names)}
        if (
            kind != "adapter"
            and "config.json" in names
            and any(n.endswith(".safetensors") for n in names)
        ):
            return {"kind": kind, "dir": sub, "files": sorted(names)}
    return None


def tags_of(sm, arn):
    return {t["Key"]: t["Value"] for t in sm.list_tags(ResourceArn=arn).get("Tags", [])}


def infer(job, tags, recipe, recipe_source, adapter_present):
    """Base model, technique, PEFT type and recipe family from the job's tags, its hyperparameters, its
    JumpStart model channel and, for a 1P recipe, the recipe. `recipe` is the recipe's text or None.
    """
    found: dict[str, dict[str, Optional[str]]] = {
        k: {"value": None, "source": None}
        for k in ("base_model", "technique", "peft", "recipe_family")
    }
    hp = job.get("HyperParameters") or {}

    def hp_value(keys):
        for key in keys:
            value = str(hp.get(key) or "").strip()
            if value and value.lower() not in ("none", "null"):
                return key, value
        return None, None

    key, value = hp_value(HP_BASE_MODEL)
    if tags.get(MODEL_ID_TAG):
        found["base_model"] = {"value": tags[MODEL_ID_TAG], "source": f"job tag {MODEL_ID_TAG}"}
    elif key:
        found["base_model"] = {"value": value, "source": f"job hyperparameter {key}"}
    else:
        for ch in job.get("InputDataConfig", []):
            uri = ch.get("DataSource", {}).get("S3DataSource", {}).get("S3Uri", "")
            m = JUMPSTART_CACHE.match(uri)
            if m:
                found["base_model"] = {
                    "value": m.group("model"),
                    "source": f"input channel {ch['ChannelName']} ({uri})",
                }
                break
    if not found["base_model"]["value"] and recipe:
        m = re.search(
            r"^\s*(?:model_name_or_path|hf_model_name_or_path|path):\s*['\"]?([A-Za-z0-9][\w.\-]*/[\w.\-]+)['\"]?\s*$",
            recipe,
            re.M,
        )
        if m:
            found["base_model"] = {"value": m.group(1), "source": f"{recipe_source} model path"}

    key, value = hp_value(HP_TECHNIQUE)
    if tags.get(TECHNIQUE_TAG):
        found["technique"] = {
            "value": tags[TECHNIQUE_TAG].upper(),
            "source": f"job tag {TECHNIQUE_TAG}",
        }
    elif key:
        found["technique"] = {"value": value.upper(), "source": f"job hyperparameter {key}"}
    elif recipe:
        names = " ".join(
            re.findall(r"^\s*(?:project_name|experiment_name|display_name):\s*(.+)$", recipe, re.M)
        ).lower()
        hits = [t for t in TECHNIQUES if re.search(rf"(^|[_\-\s]){t.lower()}([_\-\s]|$)", names)]
        if len(hits) == 1:
            found["technique"] = {"value": hits[0], "source": f"{recipe_source} trainer names"}

    key, value = hp_value(HP_PEFT)
    if adapter_present:
        found["peft"] = {"value": "LORA", "source": "checkpoints/hf/adapter_config.json"}
    elif key:
        lowered = value.lower()
        if key == "lora_rank" and lowered.isdigit():
            peft = "LORA" if int(lowered) > 0 else "FULLRANK"
        elif key == "use_lora" and lowered in ("true", "false", "1", "0"):
            peft = "LORA" if lowered in ("true", "1") else "FULLRANK"
        elif value.upper() in ("LORA", "FULLRANK"):
            peft = value.upper()
        elif value.upper() in ("FULL", "FFT", "NONE"):
            peft = "FULLRANK"
        else:
            peft = None
        if peft:
            found["peft"] = {"value": peft, "source": f"job hyperparameter {key}"}
    elif recipe:
        m = re.search(r"^\s*lora_rank:\s*(\d+)", recipe, re.M)
        if m:
            found["peft"] = {
                "value": "LORA" if int(m.group(1)) > 0 else "FULLRANK",
                "source": f"{recipe_source} lora_rank",
            }
    image = job.get("AlgorithmSpecification", {}).get("TrainingImage", "")
    # Match the family as a token of the image name: "serverless" or "overlay" contain "verl".
    if re.search(r"(^|[/:_.-])verl([/:_.-]|$)", image):
        found["recipe_family"] = {"value": "verl", "source": "training image"}
    elif re.search(r"(^|[/:_.-])llm-?ft([/:_.-]|$)", image):
        found["recipe_family"] = {"value": "llmft", "source": "training image"}
    return found


def recipe_channel_uri(job):
    """The S3 URI of the job's 1P recipe, from its `recipe` input channel, or None."""
    for ch in job.get("InputDataConfig", []):
        uri = ch.get("DataSource", {}).get("S3DataSource", {}).get("S3Uri", "")
        if ch.get("ChannelName") == "recipe" and uri.endswith((".yaml", ".yml")):
            return uri
    return None


def hub_model_for(sm, hf_id):
    """The SageMakerPublicHub model ID whose @huggingface-id keyword is this Hugging Face ID, or None."""
    want = "@huggingface-id:" + hf_id.lower()
    kwargs = {"HubName": "SageMakerPublicHub", "HubContentType": "Model", "MaxResults": 100}
    try:
        while True:
            page = sm.list_hub_contents(**kwargs)
            for summary in page.get("HubContentSummaries", []):
                if want in [k.lower() for k in summary.get("HubContentSearchKeywords") or []]:
                    return summary["HubContentName"]
            if not page.get("NextToken"):
                return None
            kwargs["NextToken"] = page["NextToken"]
    except Exception:  # noqa: BLE001 -- unresolved: reported as not a Hub ID
        return None


def existing_package(sm, job_arn):
    """The job's model package: the one whose metadata records the job's ARN (onboard_external_training_job_register_output.py
    writes trainingJobArn), else a model package the job's trial component ContributedTo in lineage.
    """
    if not job_arn:
        return None
    hits = sm.search(
        Resource="ModelPackage",
        SearchExpression={
            "Filters": [
                {
                    "Name": "CustomerMetadataProperties.trainingJobArn",
                    "Operator": "Equals",
                    "Value": job_arn,
                }
            ]
        },
    ).get("Results", [])
    for h in hits:
        arn = h.get("ModelPackage", {}).get("ModelPackageArn")
        if arn:
            return arn
    return lineage_package(sm, job_arn)


def lineage_package(sm, job_arn):
    """A model package linked in lineage from the job's service-created trial component, or None."""
    tc_arn = (
        job_arn.replace(":training-job/", ":experiment-trial-component/", 1) + "-aws-training-job"
    )
    try:
        links = sm.list_associations(SourceArn=tc_arn, DestinationType="Model").get(
            "AssociationSummaries", []
        )
    except Exception:  # noqa: BLE001 -- lineage is a fallback
        return None
    for link in links:
        dest = link.get("DestinationArn", "")
        if ":model-package/" in dest:
            return dest
        if ":artifact/" not in dest:
            continue
        try:
            uri = sm.describe_artifact(ArtifactArn=dest).get("Source", {}).get("SourceUri", "")
        except Exception:  # noqa: BLE001
            continue
        if ":model-package/" in uri:
            return uri
    return None


def package_facts(sm, package_arn):
    """Base model, technique and PEFT type recorded on a model package, each with its source."""
    found: dict[str, dict[str, str]] = {}
    try:
        pkg = sm.describe_model_package(ModelPackageName=package_arn)
    except Exception:  # noqa: BLE001 -- reported as not found
        return found
    where = f"model package {package_arn}"
    containers = (pkg.get("InferenceSpecification") or {}).get("Containers") or [{}]
    base = containers[0].get("BaseModel") or pkg.get("BaseModel") or {}
    if base.get("HubContentName"):
        found["base_model"] = {
            "value": base["HubContentName"],
            "source": f"{where} Containers[0].BaseModel",
        }
    meta = pkg.get("CustomerMetadataProperties") or {}
    technique = (meta.get("customization_technique") or "").upper()
    if technique:
        found["technique"] = {
            "value": technique,
            "source": f"{where} metadata customization_technique",
        }
    peft = (meta.get("peft") or "").upper()
    recipe = (base.get("RecipeName") or "").lower()
    if peft:
        found["peft"] = {"value": peft, "source": f"{where} metadata peft"}
    elif recipe:
        if re.search(r"(^|[_\-])lora([_\-]|$)", recipe):
            found["peft"] = {"value": "LORA", "source": f"{where} recipe {base['RecipeName']}"}
        elif re.search(r"(^|[_\-])(fft|full)([_\-]|$)", recipe):
            found["peft"] = {"value": "FULLRANK", "source": f"{where} recipe {base['RecipeName']}"}
    return found


def check(sm, s3, args, account_id):
    sampler = Sampler(s3, args.max_sample_bytes)
    job, tags, job_arn = {}, {}, None
    if args.training_job_name:
        job = sm.describe_training_job(TrainingJobName=args.training_job_name)
        job_arn = job["TrainingJobArn"]
        tags = tags_of(sm, job_arn)
        model_uri = job.get("ModelArtifacts", {}).get("S3ModelArtifacts", "")
        compression = job.get("OutputDataConfig", {}).get("CompressionType", "GZIP")
    else:
        model_uri, compression = args.model_s3_uri, "NONE"
    if model_uri.endswith(".tar.gz"):
        compression = "GZIP"
    source = {
        "training_job": args.training_job_name,
        "training_job_arn": job_arn,
        "model_s3_uri": model_uri,
        "compression": compression,
    }
    checks, stops = [], []

    def add(row, status, detail):
        checks.append({"row": row, "status": status, "detail": detail})

    def no_output(detail):
        add("job_output", "notify", detail)
        stops.append({"row": "job_output", "steps": ["register", "evaluate", "deploy"]})
        return {
            "source": source,
            "found": {},
            "weights": None,
            "package": None,
            "checks": checks,
            "stops": stops,
            "ready": False,
        }

    status = job.get("TrainingJobStatus") if args.training_job_name else None
    reason = job.get("FailureReason") or job.get("SecondaryStatus") or ""
    ended = f"the job is {status or 'unknown'}" + (
        f" ({reason})" if status != "Completed" and reason else ""
    )
    if args.training_job_name and not model_uri:
        # A job that is still running, failed or was stopped has no model output to check.
        source["status"], source["failure_reason"] = status, job.get("FailureReason")
        return no_output(
            f"{ended} and has no model output, so there is nothing to import, register, evaluate or deploy"
        )
    if status and status != "Completed":
        # A job that did not complete can still name an output location that holds nothing.
        source["status"], source["failure_reason"] = status, job.get("FailureReason")
        try:
            bucket, key = split_s3(model_uri)
            if compression == "GZIP":
                s3.head_object(Bucket=bucket, Key=key)
                empty = False
            else:
                listed = s3.list_objects_v2(Bucket=bucket, Prefix=key.rstrip("/") + "/", MaxKeys=1)
                empty = not listed.get("Contents")
        except (
            Exception
        ) as e:  # noqa: BLE001 -- a missing object is the answer, anything else is checked below
            code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
            empty = code in ("404", "NoSuchKey", "NotFound")
        if empty:
            return no_output(
                f"{ended} and wrote no model output, so there is nothing to import, register, evaluate or deploy"
            )
        add(
            "job_status",
            "notify",
            f"{ended}: its output may be incomplete, so check it before relying on it",
        )

    if not model_uri:
        return no_output(
            "no model output was given, so there is nothing to import, register, evaluate or deploy"
        )

    bucket, prefix = split_s3(model_uri)
    prefix = prefix.rstrip("/") + "/" if prefix and compression != "GZIP" else prefix

    # Same account and region, readable.
    readable, files, truncated, cross_region = True, {}, False, False
    try:
        loc = bucket_region(
            s3.get_bucket_location(Bucket=bucket, ExpectedBucketOwner=account_id).get(
                "LocationConstraint"
            )
        )
        if loc != args.region:
            cross_region = True
            add(
                "account_region_access",
                "fix",
                f"the output is in {loc} and the project is in {args.region}: it needs to be copied into the project's bucket",
            )
        if compression != "GZIP" and not cross_region:
            files, truncated = list_keys(s3, bucket, prefix)
    except Exception as e:  # noqa: BLE001 -- reported, never raised
        code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
        # GetBucketLocation is its own permission, and it fails for a bucket another account owns. Try
        # the listing before calling the output unreadable.
        try:
            if compression != "GZIP":
                files, truncated = list_keys(s3, bucket, prefix)
            else:
                s3.head_object(Bucket=bucket, Key=prefix)
            add(
                "account_region_access",
                "notify",
                f"s3://{bucket}/{prefix} is readable with the current credentials, but its region and owner could not be confirmed ({code}): if it is in another account or region, evaluation and deployment may not work until it is copied into the project's bucket",
            )
        except Exception:  # noqa: BLE001 -- unreadable: reported below
            readable = False
            add(
                "account_region_access",
                "notify",
                f"the current credentials can't read s3://{bucket}/{prefix} ({code}), so evaluation and deployment may not work until the project's execution role can",
            )
            stops.append({"row": "account_region_access", "steps": ["evaluate", "deploy"]})
    if readable and not any(c["row"] == "account_region_access" for c in checks):
        add(
            "account_region_access",
            "ok",
            f"s3://{bucket}/{prefix} is in {args.region} and readable with the current credentials",
        )

    # Weights format.
    weights, config, recipe, recipe_source = None, None, None, None
    if compression == "GZIP":
        add(
            "weights_format",
            "notify",
            "requirement: uncompressed Hugging Face format weights (config, safetensors, tokenizer). This job's output is a compressed archive (model.tar.gz), so the format can't be confirmed, and registering, evaluating and deploying may not work",
        )
        stops.append({"row": "weights_format", "steps": ["register", "evaluate", "deploy"]})
    elif cross_region:
        add(
            "weights_format",
            "notify",
            "not checked: the output is in another region, so it is checked once it is copied into the project's bucket",
        )
    elif readable:
        weights = find_weights(files)
        if "training_config.yaml" in files:
            try:
                recipe = sampler.read_small(bucket, prefix + "training_config.yaml").decode(
                    "utf-8", "replace"
                )
                recipe_source = "training_config.yaml"
            except (
                Exception
            ):  # noqa: BLE001 -- unreadable or too large: the other recipe sources remain
                recipe = None
        if not weights:
            add(
                "weights_format",
                "notify",
                f"no Hugging Face weights found under s3://{bucket}/{prefix} (config.json plus .safetensors, or an adapter): registration and everything after it may fail"
                + (" (listing truncated)" if truncated else ""),
            )
            stops.append({"row": "weights_format", "steps": ["register", "evaluate", "deploy"]})
        else:
            d = prefix + weights["dir"]
            problems = []
            try:
                if weights["kind"] != "adapter":
                    config = json.loads(sampler.read_small(bucket, d + "config.json"))
                    st = next(n for n in weights["files"] if n.endswith(".safetensors"))
                    header = sampler.safetensors_header(bucket, d + st)
                    if not any(k != "__metadata__" for k in header):
                        problems.append(f"{st} has no tensors in its header")
                    # An adapter uses its base model's tokenizer, so only full weights need one.
                    if not any(n in weights["files"] for n in TOKENIZER_FILES):
                        problems.append("no tokenizer file")
            except SampleTooLarge as e:
                problems.append(f"{e}; ask the customer to confirm the format")
            except (ValueError, KeyError, StopIteration) as e:
                problems.append(f"could not parse a header ({e})")
            except (
                Exception
            ) as e:  # noqa: BLE001 -- one unreadable object is a notify, not a failed check
                problems.append(
                    f"could not read the weights ({type(e).__name__}); ask the customer to confirm the format"
                )
            if problems:
                add(
                    "weights_format",
                    "notify",
                    f"{weights['dir'] or 'root'}: " + "; ".join(problems),
                )
            else:
                add(
                    "weights_format",
                    "ok",
                    f"Hugging Face format in {weights['dir'] or 'the output root'} ",
                )
    else:
        # The output could not be listed (for example ListObjects denied), so the weights are unconfirmed.
        add(
            "weights_format",
            "notify",
            f"not checked: s3://{bucket}/{prefix} could not be listed, so the weights could not be confirmed and registration may fail",
        )
        stops.append({"row": "weights_format", "steps": ["register", "evaluate", "deploy"]})

    # For a 1P recipe, the recipe the job read (its recipe channel) when the output has no copy of it.
    if recipe is None and recipe_channel_uri(job):
        rb, rk = split_s3(recipe_channel_uri(job))
        try:
            recipe = sampler.read_small(rb, rk).decode("utf-8", "replace")
            recipe_source = f"recipe {recipe_channel_uri(job)}"
        except (
            Exception
        ):  # noqa: BLE001 -- unreadable or too large: the other sources and the customer remain
            recipe = None
    adapter_present = "checkpoints/hf/adapter_config.json" in files
    found = infer(job, tags, recipe, recipe_source, adapter_present)
    # A package registered for the job carries what the job's own metadata lacks.
    package = None
    try:
        package = existing_package(sm, job_arn)
    except Exception:  # noqa: BLE001 -- the lookup is a convenience
        package = None
    if package and any(not found[k]["value"] for k in ("base_model", "technique", "peft")):
        for key, fact in package_facts(sm, package).items():
            if not found[key]["value"]:
                found[key] = fact
    for key, value in (
        ("base_model", args.base_model),
        ("technique", args.technique),
        ("peft", args.peft),
    ):
        if value and not found[key]["value"]:
            found[key] = {
                "value": value.upper() if key != "base_model" else value,
                "source": f"--{key.replace('_', '-')}",
            }
    # A Hugging Face ID (from a hyperparameter, the recipe or the customer) names the Hub model whose
    # @huggingface-id keyword it is; registration needs the Hub model ID.
    if found["base_model"]["value"] and "/" in found["base_model"]["value"]:
        hub_id = hub_model_for(sm, found["base_model"]["value"])
        if hub_id:
            found["base_model"] = {
                "value": hub_id,
                "source": f"{found['base_model']['source']} ({found['base_model']['value']}, Hub model {hub_id})",
            }
    missing = [k for k in ("base_model", "technique", "peft") if not found[k]["value"]]
    if missing:
        add(
            "base_model_technique",
            "ask",
            "not found on the job"
            + (" or its model package" if package else "")
            + ": "
            + ", ".join(missing),
        )
    else:
        add(
            "base_model_technique",
            "ok",
            ", ".join(
                f"{k}={found[k]['value']} ({found[k]['source']})"
                for k in ("base_model", "technique", "peft")
            ),
        )

    # Supported base model and technique: registration records a Hub fine-tuning recipe on the package,
    # and deploy reads that recipe's hosting configurations.
    technique = found["technique"]["value"]
    base_model = found["base_model"]["value"]
    no_hub_recipe = (
        "it is registered under the name given, and deployment has no ready-made hosting settings, so the customer chooses "
        "the instance type and container (best effort)"
    )
    if technique and technique not in TECHNIQUES:
        add(
            "supported_model",
            "notify",
            f"technique {technique} is not one of {', '.join(TECHNIQUES)}, the techniques the agent registers, evaluates and deploys, so those steps may not work",
        )
        stops.append({"row": "supported_model", "steps": ["register", "evaluate", "deploy"]})
    elif base_model:
        recipes = hub_recipes(sm, base_model)
        lora = found["peft"]["value"] == "LORA"
        if recipes is None:
            add(
                "supported_model",
                "notify",
                f"{base_model} is not a model the agent has deployment settings for: {no_hub_recipe}",
            )
        elif technique and found["peft"]["value"]:
            if any(r[0] == technique and r[1] == lora for r in recipes):
                add(
                    "supported_model",
                    "ok",
                    f"{base_model} has a {technique} {'LoRA' if lora else 'full'} recipe with hosting configurations",
                )
            else:
                add(
                    "supported_model",
                    "notify",
                    f"the agent has no deployment settings for {base_model} with {technique} {'LoRA' if lora else 'full fine-tuning'}: {no_hub_recipe}",
                )
        else:
            add(
                "supported_model",
                "ask",
                f"{base_model} is a Hub model; which recipe applies is checked once the technique and LoRA or full are known",
            )
    else:
        add("supported_model", "ask", "checked once the base model is known")

    # Project tags.
    if job_arn:
        want = {
            PROJECT_TAG: args.project_id,
            DOMAIN_TAG: args.domain_arn,
            USER_PROFILE_TAG: args.user_profile_arn,
        }
        absent = [k for k, v in want.items() if k not in tags]
        if absent:
            add(
                "project_tags",
                "fix",
                "missing "
                + ", ".join(absent)
                + ": add them to the job and link the job to the project",
            )
        elif args.project_id and tags.get(PROJECT_TAG) != args.project_id:
            add(
                "project_tags",
                "notify",
                f"the job is tagged for project {tags[PROJECT_TAG]}, not {args.project_id}",
            )
        else:
            add("project_tags", "ok", "project, domain and user-profile tags present")
    else:
        add(
            "project_tags",
            "notify",
            "no training job: the registered package is linked to the project instead",
        )

    # MLflow.
    # The Experiments tab finds the experiment from the trial component's SageMaker.Mlflow* parameters
    # or the job's MlflowDetails, so the link is judged there; the hyperparameters are a fallback for a
    # job whose component could not be read.
    hp = job.get("HyperParameters", {}) or {}
    tc_params = trial_component_params(sm, args.training_job_name) if job_arn else None
    tc_run = ((tc_params or {}).get("SageMaker.MlflowRunId") or {}).get("StringValue")
    details_run = (job.get("MlflowDetails") or {}).get("MlflowRunId")
    if not job_arn:
        # Weights in S3 with no training job: there is no trial component to link a run to.
        add(
            "mlflow_run",
            "notify",
            "no training job: there is no run to link, so the model has no training metrics in Experiments",
        )
        stops.append({"row": "mlflow_run", "steps": ["metrics"]})
    elif tc_run:
        add("mlflow_run", "ok", f"MLflow run {tc_run} is linked to the job")
    elif details_run:
        add("mlflow_run", "ok", f"MLflow run {details_run} is linked to the job")
    elif tc_params is None and hp.get("SageMaker.MlflowRunId"):
        add(
            "mlflow_run",
            "ok",
            f"MLflow run {hp['SageMaker.MlflowRunId']} is named in the job's settings",
        )
    else:
        # An MLflow app the job was associated with: its hyperparameters, its environment variables, its
        # recipe's mlflow block, or the customer's answer (--mlflow-app-arn).
        app = mlflow_app_of(job, recipe, args.mlflow_app_arn)
        if app:
            add(
                "mlflow_run",
                "fix",
                f"the job was associated with MLflow app {app['arn']} ({app['source']})"
                + (f", run {app['run_id']}" if app.get("run_id") else "")
                + ", but no run is linked to the job, so the model does not show in Experiments: "
                + (
                    "link that run"
                    if app.get("run_id")
                    else "find the job's run in that app, else ask the customer for its run ID, and link it"
                )
                + ". Training metrics can't be added afterwards, so the charts stay empty",
            )
        elif args.no_mlflow_app:
            add(
                "mlflow_run",
                "notify",
                "no MLflow app was associated with the job, so there is no run, no training metrics and no Experiments row for the model. "
                "Registering, evaluating and deploying are not affected",
            )
            stops.append({"row": "mlflow_run", "steps": ["metrics"]})
        else:
            add(
                "mlflow_run",
                "ask",
                "no MLflow app found on the job: was an MLflow app associated with it and, if so, what is its ARN and the job's run ID?",
            )

    # Architecture.
    if config is not None:
        arch = config.get("architectures") or []
        if len(arch) == 1 and arch[0].endswith("ForCausalLM"):
            add("architecture", "ok", f"{arch[0]} ({config.get('model_type')})")
        else:
            add(
                "architecture",
                "notify",
                f"requirement: an architecture the standard hosting container serves (a single causal-LM head). This model's architectures are {arch}, so evaluating it (and placing it on the leaderboard) and deploying it need the customer's own inference image, best effort. It can still be registered",
            )
            stops.append({"row": "architecture", "steps": ["evaluate", "deploy"]})
    elif weights and weights["kind"] == "adapter":
        add("architecture", "ok", "adapter on the base model's architecture")
    elif compression == "GZIP":
        add("architecture", "notify", "not checked: the output is compressed")
    elif cross_region:
        add(
            "architecture",
            "notify",
            "not checked: the output is in another region, so it is checked once it is copied into the project's bucket",
        )
    else:
        add("architecture", "notify", "the architecture could not be read from config.json")

    # Deploy.
    if weights and weights["kind"] in ("merged", "root"):
        add("deploy_weights", "ok", f"merged weights in {weights['dir'] or 'the output root'}")
    elif weights and weights["kind"] == "adapter":
        add(
            "deploy_weights",
            "fix" if found["base_model"]["value"] else "ask",
            "only a LoRA adapter: it is deployed on its base model"
            + ("" if found["base_model"]["value"] else ", which the customer still needs to name"),
        )
    elif compression == "GZIP":
        add("deploy_weights", "notify", "not checked: the output is compressed")
    elif cross_region:
        add(
            "deploy_weights",
            "notify",
            "not checked: the output is in another region, so it is checked once it is copied into the project's bucket",
        )
    else:
        add(
            "deploy_weights",
            "notify",
            "neither merged weights nor a LoRA adapter was found: deploy will fail",
        )
        stops.append({"row": "deploy_weights", "steps": ["deploy"]})

    return {
        "source": source,
        "found": found,
        "weights": weights,
        "package": package,
        "checks": checks,
        "stops": stops,
        "ready": all(c["status"] == "ok" for c in checks),
    }


MLFLOW_APP_ARN = re.compile(
    r"arn:aws[\w-]*:sagemaker:[a-z0-9-]+:\d{12}:mlflow-(?:app|tracking-server)/[\w-]+"
)


def mlflow_app_of(job, recipe, answered_arn=None):
    """The MLflow app the job was associated with, {"arn", "source", "run_id"}, or None. Read from the
    SageMaker.Mlflow* hyperparameters and MLFLOW_* environment variables the agent passes to BYOC jobs, a 1P recipe's mlflow block, then the customer's answer.
    """
    hp = job.get("HyperParameters") or {}
    env = job.get("Environment") or {}
    candidates = (
        (
            hp.get("SageMaker.MlflowResourceArn"),
            "job hyperparameter SageMaker.MlflowResourceArn",
            hp.get("SageMaker.MlflowRunId"),
        ),
        (
            env.get("MLFLOW_TRACKING_URI"),
            "job environment MLFLOW_TRACKING_URI",
            env.get("MLFLOW_RUN_ID"),
        ),
    )
    for value, source, run_id in candidates:
        m = MLFLOW_APP_ARN.search(str(value or ""))
        if m:
            return {"arn": m.group(0), "source": source, "run_id": (run_id or "").strip() or None}
    if recipe:
        block = re.search(r"^(\s*)mlflow:\s*$((?:\n\1\s+.*)+)", recipe, re.M)
        text = block.group(2) if block else ""
        m = MLFLOW_APP_ARN.search(text)
        if m:
            run = re.search(r"^\s*run_id:\s*['\"]?([0-9a-f]{32})", text, re.M)
            return {
                "arn": m.group(0),
                "source": "the recipe's mlflow block",
                "run_id": run.group(1) if run else None,
            }
    if answered_arn:
        m = MLFLOW_APP_ARN.search(answered_arn)
        if m:
            return {"arn": m.group(0), "source": "--mlflow-app-arn", "run_id": None}
    return None


def trial_component_params(sm, job_name):
    """Parameters of the job's service-created trial component, or None when it cannot be read."""
    try:
        return (
            sm.describe_trial_component(TrialComponentName=f"{job_name}-aws-training-job").get(
                "Parameters"
            )
            or {}
        )
    except Exception:  # noqa: BLE001 -- unreadable: fall back to the job's own fields
        return None


def hub_recipes(sm, base_model):
    """(technique, is_lora) for each fine-tuning recipe with hosting configurations, or None when the
    base model is not a SageMakerPublicHub model."""
    try:
        doc = json.loads(
            sm.describe_hub_content(
                HubName="SageMakerPublicHub", HubContentType="Model", HubContentName=base_model
            )["HubContentDocument"]
        )
    except Exception:  # noqa: BLE001 -- not found or not readable: reported as unknown
        return None
    return [
        ((r.get("CustomizationTechnique") or "").upper(), (r.get("Peft") or "").upper() == "LORA")
        for r in doc.get("RecipeCollection", [])
        if r.get("Type", "FineTuning") == "FineTuning"
        and r.get("CustomizationTechnique")
        and r.get("HostingConfigs")
    ]


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--region", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--training-job-name")
    g.add_argument("--model-s3-uri")
    p.add_argument("--base-model")
    p.add_argument("--technique", type=str.upper)
    p.add_argument("--peft", type=str.upper, choices=("LORA", "FULLRANK"))
    p.add_argument("--project-id")
    p.add_argument("--domain-arn")
    p.add_argument("--user-profile-arn")
    p.add_argument("--account-id")
    p.add_argument("--max-sample-bytes", type=int, default=DEFAULT_MAX_SAMPLE_BYTES)
    m = p.add_mutually_exclusive_group()
    m.add_argument(
        "--mlflow-app-arn", help="the customer's answer: the MLflow app the job was associated with"
    )
    m.add_argument(
        "--no-mlflow-app",
        action="store_true",
        help="the customer's answer: no MLflow app was associated with the job",
    )
    a = p.parse_args(argv)
    if a.model_s3_uri and not a.base_model:
        p.error("--model-s3-uri needs --base-model")
    if a.max_sample_bytes <= 0:
        p.error("--max-sample-bytes must be positive")
    return a


def main(argv=None, session=None):
    args = parse(argv if argv is not None else sys.argv[1:])
    if session is None:
        import boto3

        session = boto3.Session(region_name=args.region)
    sm = session.client("sagemaker", region_name=args.region)
    s3 = session.client("s3", region_name=args.region)
    try:
        account = (
            args.account_id
            or session.client("sts", region_name=args.region).get_caller_identity()["Account"]
        )
        result = check(sm, s3, args, account)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
        return 3
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
