# CodeArtifacts job — caller-supplied code (references/agent-code-jobs.md)
# Submits ONE synthetic dataset generation job that runs the caller's own generation.py and
# verifiers.py from S3, under an exact job name, and prints the job name and ARN. With WAIT = True
# it then waits and prints the job's status and DataSet. Nothing else: the caller records the job
# in its run log and collects the output as agent-code-jobs.md says.
#
# Prerequisites: the SDK is installed as Step 1c of the overview says, and the code files passed
# § Check before upload of references/agent-code-jobs.md and are uploaded under CODE_S3_PREFIX.
# Every bracketed placeholder is filled by the agent; § Launch, record and re-attach of
# references/agent-code-jobs.md has a row for each placeholder (expected format and an example).
# Dependencies: sagemaker-core, sagemaker-train, boto3.

# Cell 0 [markdown]: CodeArtifacts synthetic dataset generation job
# ⚠️ A job whose code calls a model uses Amazon Bedrock. [Bedrock Service Terms](https://aws.amazon.com/service-terms/) and pricing apply.
# The job bills the account from its launch and cannot be undone.

# Cell 1: Configuration and imports

import json

import boto3
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session
from sagemaker.core.resources import Job  # the lookup of a job by its name (Cell 3, a taken name)
from sagemaker.core.shapes import Tag  # the tag type generate() takes; the SDK sends it as Key/Value
from sagemaker.ai_registry import DataPreparer, DatasetJobConfig

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

REGION = "[REGION]"                      # the run's region, e.g. "us-west-2"
ROLE_ARN = "[ROLE_ARN]"                  # the execution role, "arn:aws:iam::<account>:role/<name>"
JOB_NAME = "[JOB_NAME]"                  # the job's exact name, holding its attempt: ASCII letters, digits and hyphens, at most 63 characters
DATASET_NAME = "[DATASET_NAME]"          # the DataSet the job registers; JOB_NAME unless the caller names another
CODE_S3_PREFIX = "[CODE_S3_PREFIX]"      # "s3://.../code/<version>/": the prefix holding generation.py and verifiers.py, ending in "/"
INPUT_DATA_S3_URI = [INPUT_DATA_S3_URI]  # "s3://.../" (quoted) when the job reads input, else None (unquoted)
OUTPUT_S3_URI = "[OUTPUT_S3_URI]"        # S3 prefix the job writes its output under
NUM_SAMPLES = [NUM_SAMPLES]              # an integer: the input item count for indexed code, the sample count for sampling code
GENERATION_MODEL = [GENERATION_MODEL]    # "<model id>" (quoted) when generator calls a model, else None (unquoted): a zero-LLM job sends no ModelConfig
VERIFICATION_MODEL = [VERIFICATION_MODEL]  # "<model id>" (quoted) when verify_sample calls a model, else None (unquoted)
WAIT = [WAIT]                            # True: wait for the job and print its result. False: start it, print its name and ARN, and end
ATTACH_JOB_ARN = [ATTACH_JOB_ARN]        # None, or the ARN this copy printed when it launched the job with WAIT = False: attach to it, no submission (needs WAIT = True)
PROJECT_ID = [PROJECT_ID]                # "<ProjectId>" (quoted) when a SageMaker Project is active in the conversation, else None (unquoted): the job then carries no tag
TAGS = [TAGS]                            # a list of Tag(key=..., value=...) objects: the caller's own tags, [] for none; don't repeat a key sagemaker:project-id already sets
TAGS = TAGS or []                        # guard against TAGS being set to None instead of []
if PROJECT_ID:
    TAGS.append(Tag(key="sagemaker:project-id", value=PROJECT_ID))

CATEGORY = "SyntheticDataGeneration"


def _has_code(error, wanted):
    """True when `error`, or an error it was raised from, carries the service error code `wanted`."""
    for _ in range(10):  # the error, then the errors it was raised from
        if error is None:
            return False
        response = getattr(error, "response", None)
        code = (response.get("Error") or {}).get("Code") if isinstance(response, dict) else None
        if code == wanted or (code is None and wanted in str(error)):
            return True
        error = error.__cause__ or error.__context__
    return False

# Cell 2: Assemble the job configuration

if (not JOB_NAME.isascii() or JOB_NAME.startswith("-") or not JOB_NAME.replace("-", "").isalnum()
        or len(JOB_NAME) > 63):
    raise ValueError(f"JOB_NAME must start with a letter or digit, use only ASCII letters, digits and hyphens, "
                     f"and have at most 63 characters; got {JOB_NAME!r}")
if not (CODE_S3_PREFIX.startswith("s3://") and CODE_S3_PREFIX.endswith("/")):
    raise ValueError(f"CODE_S3_PREFIX must be an s3:// prefix ending in '/'; got {CODE_S3_PREFIX!r}")
if ATTACH_JOB_ARN and not WAIT:
    raise ValueError("ATTACH_JOB_ARN collects a launched job, so it needs WAIT = True")

generation_config = {
    "DatasetSpecification": {
        "CodeArtifacts": {  # the file names must be exactly generation.py and verifiers.py (api-reference.md)
            "GenerationCodeS3Uri": CODE_S3_PREFIX + "generation.py",
            "VerifiersCodeS3Uri": CODE_S3_PREFIX + "verifiers.py",
        },
    },
    "NumSamples": NUM_SAMPLES,
}
model_config = {}
if GENERATION_MODEL:
    model_config["SampleGenerationModelConfig"] = {"ModelId": GENERATION_MODEL}
if VERIFICATION_MODEL:
    model_config["SampleVerificationModelConfigs"] = [{"ModelId": VERIFICATION_MODEL}]
if model_config:  # a zero-LLM job omits ModelConfig entirely, so the service calls no model
    generation_config["ModelConfig"] = model_config
if INPUT_DATA_S3_URI:
    generation_config["InputDataS3Uri"] = INPUT_DATA_S3_URI

config = DatasetJobConfig(
    dataset_name=DATASET_NAME,
    generation_config=generation_config,
    output_data_config={"S3OutputPath": OUTPUT_S3_URI},
)
tags = TAGS or None

# Cell 3: Submit, or attach to the job of this name

session = Session(boto_session=boto3.Session(region_name=REGION))
preparer = DataPreparer(sagemaker_session=session, role=ROLE_ARN)

if ATTACH_JOB_ARN:
    # This copy launched the job earlier (WAIT = False): attach to it and wait below; no submission.
    job = DataPreparer.attach(ATTACH_JOB_ARN, wait=False, sagemaker_session=session)
else:
    try:
        # job_name= sets the exact service name, so a rerun of this copy reproduces it.
        job = preparer.generate(config, wait=False, job_name=JOB_NAME, tags=tags)
    except Exception as error:  # the job limit (ResourceLimitExceeded) or a taken name (ResourceInUse)
        if _has_code(error, "ResourceLimitExceeded"):
            # The account's limit of SDG jobs at once is reached: this call started no job. The relaunch keeps
            # JOB_NAME and its attempt (§ Limits of references/agent-code-jobs.md).
            print(json.dumps({"limit_exceeded": True, "job_name": JOB_NAME, "message": str(error)}))
            raise
        if not _has_code(error, "ResourceInUse"):
            raise
        # A job of this name exists: attach to it by its ARN and never submit it again.
        taken = Job.get(job_name=JOB_NAME, job_category=CATEGORY, session=session.boto_session)
        job = DataPreparer.attach(taken.job_arn, wait=False, sagemaker_session=session)
        print(json.dumps({"attached": True, "job_name": JOB_NAME, "job_arn": taken.job_arn}))
print(json.dumps({"job_name": JOB_NAME, "job_arn": job.job_arn}))

# Cell 4: Wait and report

if WAIT:
    job.wait()  # polls until terminal; does NOT raise on failure
    # The handle carries the DescribeJob fields after the wait. The job's DataSet is the versioned DatasetArn of
    # its JobConfigDocument (a JSON string), never a lookup by name.
    def _values(node, key):
        # Every value of `key` anywhere in the job's config document.
        if isinstance(node, dict):
            return [v for k, v in node.items() if k == key] + [x for v in node.values() for x in _values(v, key)]
        return [x for v in node for x in _values(v, key)] if isinstance(node, list) else []

    document = json.loads(job.job_config_document or "{}")
    print(json.dumps({"job_name": JOB_NAME, "job_arn": job.job_arn, "job_status": job.job_status,
                      "failure_reason": job.failure_reason, "dataset_arns": _values(document, "DatasetArn"),
                      "output_s3_uri": OUTPUT_S3_URI}, default=str))
    if job.job_status != "Completed":
        raise SystemExit(f"{JOB_NAME} ended {job.job_status}: {job.failure_reason or 'no failure reason given'}; "
                         "triage it with references/reading-synthetic-dataset-generation-job-logs.md")
else:
    print(f"Submitted; not waiting. Collect it later with ATTACH_JOB_ARN = {job.job_arn!r} and WAIT = True")
