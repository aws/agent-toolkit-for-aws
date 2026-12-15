# Cell 0 [markdown]: GenAI Evaluation Job via the SageMaker Python SDK
#
# Runs a single-turn model evaluation through the `GenAIEvaluation` job category,
# submitted with the SDK's `GenAIEvaluator` instead of raw boto3. The evaluator
# owns job naming, the job-scoped output prefix, the DescribeJob waiter, and
# score discovery, so this template is thin: configure, `evaluate()`, `wait()`,
# `scores()`.
#
# Requires a SageMaker Python SDK release that includes `GenAIEvaluator`. Run the
# `sdk-getting-started` setup first. A SageMaker-hosted candidate
# (fine-tuned model package, open JumpStart base model with an evaluation hosting
# artifact, or deployed endpoint) also needs a `GenAIEvaluator` that carries `inference_provider`; the
# build cell refuses to submit one on an SDK without it. For a JumpStart base model,
# the same cell reads the selected Hub version, refuses the base-model route when
# the model is gated, and verifies that an open model publishes an artifact the
# evaluation service can host before creating the evaluator.
#
# EvaluationCriteria (v0.1.0) is registered in Hub and resolved by CreateJob.
# For an LLM-as-Judge scorer the template also sends the selected judge model,
# and after completion it reads the run summary - the verdict, not the job
# status, says whether the bar was met. For a candidate that retrieves from a
# Bedrock Knowledge Base, GenAIEvaluator's rag_configuration carries
# EvaluationCandidate.RagConfiguration.

# Cell 1: Configuration

import json
import os
import re

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

# --- What to evaluate ---
# Base name only. The evaluator appends "-<epoch>-<6 hex>" on every evaluate()
# call, so the base may be at most 45 chars and a retry cannot collide with the
# job the previous call submitted.
JOB_NAME = "[JOB_NAME]"          # 1-45 chars: ^[a-zA-Z0-9](-*[a-zA-Z0-9])*$
ROLE_ARN = "[ROLE_ARN]"          # execution role the job assumes
# --- Which candidate to evaluate ---
# INFERENCE_PROVIDER picks who serves the candidate:
#   "BEDROCK"   - a Bedrock model id or inference profile in MODEL_ID.
#   "SAGEMAKER" - a SageMaker-hosted candidate, named by exactly one of the
#                 forms below.
INFERENCE_PROVIDER = "[INFERENCE_PROVIDER]"  # "BEDROCK" or "SAGEMAKER"
# MODEL_ID depends on the candidate:
#   BEDROCK: prefer a CROSS-REGION inference profile id (a "us." or "global."
#     prefix), e.g. "us.amazon.nova-micro-v1:0", read from the live catalog. The pod's
#     vended policy grants bedrock:InvokeModel on foundation-model in EVERY
#     region plus the region-less form specifically for these profiles, because
#     a cross-region profile is authorized against the member ARN in each member
#     region. A plain regional model id is the denial-prone choice, and picking
#     one means checking its lifecycle status first: a legacy or retired model
#     fails at invoke time.
#     https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle.html
#   SAGEMAKER, fine-tuned model package: the base model the package was trained
#     from, alongside INPUT_MODEL_PACKAGE_ARN.
#   SAGEMAKER, open JumpStart base model with an evaluation hosting artifact: the
#     base model's hub-content Model ARN, e.g. arn:aws:sagemaker:<region>:aws:hub-content/SageMakerPublicHub/Model/<model-id>/<version>.
#     A bare JumpStart model id is rejected; resolve the ARN with
#     DescribeHubContent on SageMakerPublicHub. Cell 2 also reads that exact Hub
#     version. It refuses a gated model, which must be deployed first and named
#     with ENDPOINT_ARN, and refuses an open model when the evaluation service has
#     no hosting artifact.
#   SAGEMAKER, deployed endpoint: "" - ENDPOINT_ARN names the candidate alone.
MODEL_ID = "[MODEL_ID]"
# SAGEMAKER fine-tuned candidate only: the versioned model package ARN. Requires
# MODEL_ID (its base model). "" for every other candidate.
INPUT_MODEL_PACKAGE_ARN = "[INPUT_MODEL_PACKAGE_ARN]"
# SAGEMAKER deployed-endpoint candidate only: the endpoint ARN. Leave MODEL_ID
# "" with it. "" for every other candidate.
ENDPOINT_ARN = "[ENDPOINT_ARN]"
# Bare True/False literal, never quoted. Fill in True only after the user has
# explicitly confirmed this model's EULA in the conversation: the gate in Cell 2
# and the evaluator's own validator both refuse to assume acceptance, so an
# unfilled or quoted value fails before anything is submitted.
ACCEPT_EULA = [ACCEPT_EULA]
# Bare dict literal of the decoding settings the user asked for, sent as
# EvaluationCandidate.Models[0].InferenceParams; {} for none. Names, accepted
# values and which take effect: references/decoding-settings.md.
INFERENCE_PARAMS = [INFERENCE_PARAMS]

# --- How to evaluate ---
# The criteria is registered in SageMaker Hub before this template runs. The
# service resolves it and the evaluation runtime writes the run summary record
# beside the score artifacts; Cell 6 reads it. The job's own dataset wins over the
# criteria's CustomBenchmark.Dataset, and the job names its own output path, so
# DATASET_S3_URI and S3_OUTPUT stay set here. The criteria names no judge:
# JUDGE_MODEL_ID grades every built-in and RewardPrompt scorer.
CRITERIA_ARN = "[CRITERIA_ARN]"
# Judge model id from references/supported-judge-models.md, character for
# character (the "us." inference profile id for a Nova or Claude judge: the bare
# model id of an INFERENCE_PROFILE-only model fails every row with an on-demand
# ValidationException while the job ends Completed with no scores). Set for
# a built-in LLM-as-Judge (`BuiltInEvaluator`) scorer, and for a `RewardPrompt`
# scorer set to the same model as its evaluator's JudgeModels; sent as
# EvaluationMethod.JudgeModelConfig.ModelIdentity.ModelId. Leave as "" for a
# PublicBenchmark or a `RewardFunction` scorer, which has no judge model; an empty
# value is omitted from the request.
JUDGE_MODEL_ID = "[JUDGE_MODEL_ID]"

# Always resolve this (mandatory collection step), but it may stay "". Set to a
# SageMaker Customer Leaderboard ARN to auto-ingest this evaluation's results
# into that leaderboard; leave as "" when the user has no leaderboard. When set,
# it is passed as the "sagemaker:leaderboard-arn" tag through the evaluator's
# tags=, which rides on the CreateJob request (not in the JobConfigDocument); the
# backend stamps it as the mlflow.sagemaker.leaderboard.arn run tag for
# auto-ingestion. Never invent an ARN.
LEADERBOARD_ARN = "[LEADERBOARD_ARN]"

# The customization technique the evaluated model was fine-tuned with: one of
# "SFT", "DPO", "RLVR", "RLAIF" (case-insensitive). Fill it only for a fine-tuned
# model package candidate; leave as "" for a base model, a deployed endpoint, or
# a Bedrock model. When set, it is passed as the "sagemaker:customization-technique"
# tag through the evaluator's tags=, which rides on the CreateJob request (not in
# the JobConfigDocument); the backend labels the job's leaderboard candidate with
# it. An unrecognized value is dropped by the service, so never guess — resolve it
# from the package's training job (ServerlessJobConfig.CustomizationTechnique) or
# leave it "". See ../references/tag-propagation.md "Customization Technique Tag Propagation".
CUSTOMIZATION_TECHNIQUE = "[CUSTOMIZATION_TECHNIQUE]"

# The prompt template the candidate is evaluated with, when this eval follows a
# prompt-optimization run: the optimized prompt's Prompt Management version ARN,
# read as the "optimized_prompt_uri" of the PO run's prompt artifact entry in
# run-log.jsonl (run_log.py list --kind artifact --step <po step>). Passed as the
# "sagemaker:prompt-template-arn" tag on the CreateJob request and recorded on
# the leaderboard candidate, which is keyed on it as well as on the model,
# dataset and criteria: the same model evaluated under two prompts lands as two
# candidates, so a baseline and its optimized prompt sit side by side. Leave as
# "" for an eval that is not tied to an optimized prompt. Never invent an ARN.
PROMPT_TEMPLATE_ARN = "[PROMPT_TEMPLATE_ARN]"

# Retrieval from a Bedrock Knowledge Base, for a candidate the `rag` reference
# hands off; "" for an evaluation without retrieval. A JSON object with
# "knowledge_base_arn" (the Knowledge Base ARN, in REGION), "number_of_results"
# (passages per row, 1-100) and, only for the user's own template,
# "rag_prompt_arn" (a versioned Bedrock prompt ARN; leave it out to use the
# service's default template). When set, Cell 2 passes a RagConfiguration block
# to GenAIEvaluator; when "", the request is unchanged. Not the same field as
# PROMPT_TEMPLATE_ARN above: "rag_prompt_arn" is the template the evaluation
# service fills for each row with {{search_results}} and {{prompt}}, while
# PROMPT_TEMPLATE_ARN tags a prompt-optimization run and is not read during
# retrieval.
# Agent: if the baseline's criterion is a Benchmark (mmlu_pro or gpqa_diamond),
# do not fill this: CreateJob rejects RagConfiguration with a built-in benchmark.
# Offer LLM-as-Judge or Custom Scorer and stop, as ../overview.md "Evaluating a
# candidate with retrieval" says.
RAG_CONFIGURATION_JSON = '[RAG_CONFIGURATION_JSON]'

# The active SageMaker Project's ProjectId (p-...), so the evaluation job is
# associated with the project; "" when no project is active. It is passed as the
# "sagemaker:project-id" tag through the same tags= as the leaderboard ARN.
# See ../references/tag-propagation.md "Project Tag Propagation".
PROJECT_ID = "[PROJECT_ID]"

# Any other resource tags for the evaluation job, in the {"Key": ..., "Value": ...} shape:
# the user's own tags and any tag your instructions say a created AWS resource must
# carry. They ride on the CreateJob request with the tags above; never repeat a key set
# above or list one twice, because CreateJob rejects duplicate keys.
TAGS = []  # e.g. [{"Key": "team", "Value": "ml-research"}]

# SageMaker managed MLflow App ARN (arn:...:mlflow-app/...) to track this
# evaluation's runs, metrics, and artifacts under. REQUIRED; the job's role
# needs DescribeMlflowApp and CallMlflowAppApi on it and S3 access to its
# artifact store (../overview.md § Execution role permissions). Agent: fill it
# as the MLFLOW_APP_ARN row of ../overview.md says (the active project's
# MlflowAppArn, else a picked app). Never invent an ARN.
MLFLOW_APP_ARN = "[MLFLOW_APP_ARN]"
# The MLflow experiment in that app this evaluation's run is logged to. Every
# evaluation that is compared with this one uses the same name, so a baseline and
# its candidates sit in one experiment; without a name the service creates a new
# experiment per job. Letters, digits, "-" and "_" only, up to 256 characters.
# Agent: fill it as the MLFLOW_EXPERIMENT_NAME row of ../overview.md says.
MLFLOW_EXPERIMENT_NAME = "[MLFLOW_EXPERIMENT_NAME]"

# --- Data in / results out ---
# The evaluation dataset: an S3 object (e.g. a .jsonl file) or a prefix. It is
# required for every criteria type, benchmarks included - a benchmark scores
# these records. Built-in tasks are baked into the image and receive this URI as
# dataset_path; no task code belongs in the customer's S3 location.
DATASET_S3_URI = "[DATASET_S3_URI]"
# The registered SageMaker DataSet that holds the same records, when there is
# one: its versioned hub-content DataSet ARN, e.g.
# arn:aws:sagemaker:<region>:<account>:hub-content/<hub>/DataSet/<name>/<version>.
# When set, the job names the DataSet instead of the S3 path, so its lineage and
# leaderboard entry record the DataSet; the service reads the DataSet's S3
# location at CreateJob, on the endpoint the job is submitted to. The version is
# required: lineage and the leaderboard match the DataSet by this exact ARN.
# DATASET_S3_URI stays that same location. Leave as "" when the records are not
# a registered DataSet. Never invent an ARN; ../overview.md says where to read it.
DATASET_ARN = "[DATASET_ARN]"
# Use an SSE-S3 bucket, NOT a CMK-encrypted one: a customer-managed KMS key
# fails to decrypt this category's output — a service-side limitation, not
# something this template can work around. This is a base prefix; the evaluator
# writes under a per-job child of it, and Cell 5 reads that resolved value back
# off the execution rather than recomputing it here.
S3_OUTPUT = "[S3_OUTPUT_PATH]"
SAMPLE_RECORD_COUNT = [SAMPLE_RECORD_COUNT]  # 1-50, or None to read the whole dataset

# --- Run log ---
# The run-log writer records this job's launch and its result.
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
RUN_LOG_FIELDS = [RUN_LOG_FIELDS]  # extra fields for the launch entry; {} for none

# --- A job this session did not submit ---
# The job ARN the rebuild cell (Cell 8) reads; "" when this session submits the job.
EVALUATION_ARN = "[EVALUATION_ARN]"

# Cell 2: Build the evaluator

import sys

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import record_job

from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import HubContent
from sagemaker.train.evaluate import GenAIEvaluator
from sagemaker.train.evaluate.constants import (
    GENAI_EVALUATION_SCHEMA_VERSION,
)

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# RagConfiguration: every field name of the block, in one place.
RAG_SDK_FIELD = "rag_configuration"
RAG_CONFIGURATION_FIELD = "RagConfiguration"
RAG_TYPE_FIELD = "Type"
RAG_TYPE = "BEDROCK"
RAG_KNOWLEDGE_BASE_FIELD = "KnowledgeBaseId"
RAG_RETRIEVAL_CONFIGURATION_FIELD = "RetrievalConfiguration"
RAG_VECTOR_SEARCH_FIELD = "VectorSearchConfiguration"
RAG_NUMBER_OF_RESULTS_FIELD = "NumberOfResults"
RAG_PROMPT_TEMPLATE_FIELD = "PromptTemplateArn"


def build_rag_configuration(raw):
    """Return the RagConfiguration block for RAG_CONFIGURATION_JSON, or None for ""."""
    if not raw.strip():
        return None
    try:
        settings = json.loads(raw)
    except ValueError as error:
        raise ValueError("RAG_CONFIGURATION_JSON is not valid JSON: %s" % error)
    if not isinstance(settings, dict):
        raise ValueError("RAG_CONFIGURATION_JSON must be a JSON object, not %r." % (settings,))
    unknown = sorted(set(settings) - {"knowledge_base_arn", "number_of_results", "rag_prompt_arn"})
    if unknown:
        raise ValueError("RAG_CONFIGURATION_JSON has unknown keys: %s." % ", ".join(unknown))
    arn_head = r"arn:aws[a-z\-]*:bedrock:%s:[0-9]{12}:" % re.escape(REGION)
    knowledge_base_arn = settings.get("knowledge_base_arn") or ""
    if (not isinstance(knowledge_base_arn, str)
            or not re.fullmatch(arn_head + r"knowledge-base/[0-9A-Za-z]+", knowledge_base_arn)):
        raise ValueError(
            "knowledge_base_arn must be a Bedrock Knowledge Base ARN in %s, the job's "
            "Region, not %r." % (REGION, knowledge_base_arn)
        )
    number_of_results = settings.get("number_of_results")
    if (isinstance(number_of_results, bool) or not isinstance(number_of_results, int)
            or not 1 <= number_of_results <= 100):
        raise ValueError(
            "number_of_results must be an integer from 1 to 100, not %r." % (number_of_results,)
        )
    block = {
        RAG_TYPE_FIELD: RAG_TYPE,
        # The service takes the full Knowledge Base ARN in KnowledgeBaseId, not the bare ID.
        RAG_KNOWLEDGE_BASE_FIELD: knowledge_base_arn,
        RAG_RETRIEVAL_CONFIGURATION_FIELD: {
            RAG_VECTOR_SEARCH_FIELD: {RAG_NUMBER_OF_RESULTS_FIELD: number_of_results}
        },
    }
    rag_prompt_arn = settings.get("rag_prompt_arn") or ""
    if rag_prompt_arn:
        # The service rejects a DRAFT or unversioned prompt ARN.
        if (not isinstance(rag_prompt_arn, str)
                or not re.fullmatch(arn_head + r"prompt/[0-9A-Za-z]+:[0-9]+", rag_prompt_arn)):
            raise ValueError(
                "rag_prompt_arn must be a versioned Bedrock prompt ARN in %s "
                "(arn:...:prompt/<id>:<version>), not %r." % (REGION, rag_prompt_arn)
            )
        block[RAG_PROMPT_TEMPLATE_FIELD] = rag_prompt_arn
    return block


RAG_CONFIGURATION = build_rag_configuration(RAG_CONFIGURATION_JSON)

if not isinstance(ACCEPT_EULA, bool):
    raise ValueError(
        "ACCEPT_EULA must be a bare bool literal (True or False), not %r. A quoted "
        "value reaches the service as a string and fails validation."
        % (ACCEPT_EULA,)
    )
if ACCEPT_EULA is not True:
    raise ValueError(
        "ACCEPT_EULA is False. Submit only after the user has explicitly confirmed "
        "this model's EULA in the conversation; acceptance is never assumed on "
        "their behalf, so there is no default."
    )

_HUB_CONTENT_MODEL_ARN_RE = re.compile(
    r"^arn:aws[a-z-]*:sagemaker:(?P<region>[a-z0-9-]+):"
    r"(?:aws|[0-9]{12}):hub-content/(?P<hub>[^/]+)/Model/"
    r"(?P<name>[^/]+)(?:/(?P<version>[^/]+))?$"
)


def _evaluation_hosting_artifact(document):
    """Return the S3 artifact form the evaluation service can host, if any."""
    components = document.get("InferenceConfigComponents")
    if not isinstance(components, dict):
        components = {}
    for name in ("lmi", "vllm"):
        component = components.get(name)
        if isinstance(component, dict) and component.get("HostingArtifactUri"):
            return component["HostingArtifactUri"]
    return document.get("HostingArtifactUri")


def _validate_jumpstart_base_model(model_arn):
    """Reject a gated model or one with no evaluation hosting artifact."""
    match = _HUB_CONTENT_MODEL_ARN_RE.fullmatch(model_arn)
    if not match:
        raise ValueError(
            "A SageMaker JumpStart base candidate needs MODEL_ID set to its "
            "hub-content Model ARN, not %r. Resolve the model with "
            "DescribeHubContent on SageMakerPublicHub." % (model_arn,)
        )

    request = {
        "hub_name": match.group("hub"),
        "hub_content_type": "Model",
        "hub_content_name": match.group("name"),
        "region": match.group("region"),
    }
    if match.group("version"):
        request["hub_content_version"] = match.group("version")
    hub_content = HubContent.get(**request)
    try:
        document = json.loads(hub_content.hub_content_document)
    except (AttributeError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(
            "HubContent.get returned an unreadable document for %r: %s"
            % (model_arn, error)
        ) from error
    if not isinstance(document, dict):
        raise ValueError(
            "HubContent.get returned a non-object document for %r." % model_arn
        )
    if document.get("GatedBucket") or document.get("HostingEulaUri"):
        raise ValueError(
            "The JumpStart base model %r is EULA-gated and cannot use the "
            "GenAIEvaluation base-model route. Use the model-deployment workflow "
            "to deploy it after explicit EULA acceptance, wait for the endpoint "
            "to reach InService, then set ENDPOINT_ARN to that endpoint ARN and "
            "leave MODEL_ID empty."
            % model_arn
        )
    if not _evaluation_hosting_artifact(document):
        raise ValueError(
            "The JumpStart base model %r cannot be evaluated with "
            "INFERENCE_PROVIDER=\"SAGEMAKER\": its Hub document publishes no "
            "LMI, vLLM, or top-level HostingArtifactUri for the evaluation service "
            "to host. Return to model selection. If its live catalog lists the "
            "same model on a Bedrock route, ask the user whether to evaluate it "
            "there; do not substitute a different model."
            % model_arn
        )


if INFERENCE_PROVIDER not in ("BEDROCK", "SAGEMAKER"):
    raise ValueError(
        "INFERENCE_PROVIDER must be \"BEDROCK\" or \"SAGEMAKER\", not %r."
        % (INFERENCE_PROVIDER,)
    )
if INFERENCE_PROVIDER == "BEDROCK":
    if INPUT_MODEL_PACKAGE_ARN or ENDPOINT_ARN:
        raise ValueError(
            "INPUT_MODEL_PACKAGE_ARN and ENDPOINT_ARN name SageMaker candidates; "
            "set INFERENCE_PROVIDER to \"SAGEMAKER\" or clear them."
        )
    if not MODEL_ID:
        raise ValueError("A Bedrock candidate needs MODEL_ID (a Bedrock model id).")
else:
    if ENDPOINT_ARN and (MODEL_ID or INPUT_MODEL_PACKAGE_ARN):
        raise ValueError(
            "ENDPOINT_ARN names the candidate alone; leave MODEL_ID and "
            "INPUT_MODEL_PACKAGE_ARN empty with it."
        )
    if INPUT_MODEL_PACKAGE_ARN and not MODEL_ID:
        raise ValueError(
            "A fine-tuned model package needs MODEL_ID set to the base model it "
            "was trained from."
        )
    if not (ENDPOINT_ARN or INPUT_MODEL_PACKAGE_ARN or MODEL_ID):
        raise ValueError(
            "A SageMaker candidate is an ENDPOINT_ARN, an INPUT_MODEL_PACKAGE_ARN "
            "with its base MODEL_ID, or a JumpStart base model's hub-content "
            "Model ARN in MODEL_ID."
        )
    # A judge is valid for every SageMaker candidate form: JudgeModelConfig is
    # independent of InferenceProvider, so the service passes it through for a
    # provisioned (JumpStart / fine-tuned) candidate the same way as for an
    # endpoint. No candidate-form restriction on JUDGE_MODEL_ID here.

# Feature-detect the installed GenAIEvaluator rather than pinning a version:
# pydantic v2 lists declared fields in model_fields, v1 in __fields__.
_SDK_FIELDS = set(
    getattr(GenAIEvaluator, "model_fields", None)
    or getattr(GenAIEvaluator, "__fields__", None)
    or ()
)
if INFERENCE_PROVIDER == "SAGEMAKER" and "inference_provider" not in _SDK_FIELDS:
    # An SDK without the field can only build a Bedrock candidate. Submitting
    # anyway would silently evaluate MODEL_ID as a Bedrock model.
    raise ValueError(
        "INFERENCE_PROVIDER is \"SAGEMAKER\", but the installed GenAIEvaluator has "
        "no inference_provider field and can only submit Bedrock candidates. "
        "Install a SageMaker Python SDK release whose GenAIEvaluator supports SageMaker candidates "
        "(inference_provider, input_model_package_arn, endpoint_arn), then rerun."
    )

if RAG_CONFIGURATION is not None and RAG_SDK_FIELD not in _SDK_FIELDS:
    # Without the field the SDK would submit the candidate with no retrieval,
    # and the score would read as a RAG result.
    raise ValueError(
        "RAG_CONFIGURATION_JSON is set, but the installed GenAIEvaluator has no "
        "%s field, so the candidate would be evaluated without retrieval. Rerun "
        "the sdk-getting-started setup, then run this script again." % RAG_SDK_FIELD
    )

# The SDK gate comes first so an old SDK gets the actionable upgrade error
# without making a Hub request it cannot use.
if (
    INFERENCE_PROVIDER == "SAGEMAKER"
    and not ENDPOINT_ARN
    and not INPUT_MODEL_PACKAGE_ARN
):
    _validate_jumpstart_base_model(MODEL_ID)

if "judge_model" in _SDK_FIELDS:
    EvaluatorClass = GenAIEvaluator
else:

    class GenAIEvaluatorWithJudgeModel(GenAIEvaluator):
        """Adds the judge model a GenAIEvaluator without a judge_model field does not expose."""

        def __init__(self, judge_model="", **kwargs):
            super().__init__(**kwargs)
            object.__setattr__(self, "_judge_model", judge_model)

        def build_config(self):
            config = dict(super().build_config())
            if self._judge_model:
                evaluation_method = dict(config["EvaluationMethod"])
                evaluation_method["JudgeModelConfig"] = {
                    "ModelIdentity": {"ModelId": self._judge_model}
                }
                config["EvaluationMethod"] = evaluation_method
            return config

    EvaluatorClass = GenAIEvaluatorWithJudgeModel

evaluator_kwargs = dict(
    evaluation_criteria=CRITERIA_ARN,
    dataset=DATASET_S3_URI,
    s3_output_path=S3_OUTPUT,
    accept_eula=ACCEPT_EULA,
    job_name=JOB_NAME,
    role=ROLE_ARN,
    region=REGION,
)
# The row cap is the API's root SamplingConfig.MaxRecords. An SDK that predates
# sampling_config takes it as sample_record_count, and _build_config_for_api moves it.
if SAMPLE_RECORD_COUNT is not None:
    if "sampling_config" in _SDK_FIELDS:
        evaluator_kwargs["sampling_config"] = {"MaxRecords": SAMPLE_RECORD_COUNT}
    else:
        evaluator_kwargs["sample_record_count"] = SAMPLE_RECORD_COUNT
# Identity fields go in only when set, so an SDK that predates them still
# constructs a Bedrock evaluator.
if MODEL_ID:
    evaluator_kwargs["model"] = MODEL_ID
if "inference_provider" in _SDK_FIELDS:
    evaluator_kwargs["inference_provider"] = INFERENCE_PROVIDER
if INPUT_MODEL_PACKAGE_ARN:
    evaluator_kwargs["input_model_package_arn"] = INPUT_MODEL_PACKAGE_ARN
if ENDPOINT_ARN:
    evaluator_kwargs["endpoint_arn"] = ENDPOINT_ARN
if JUDGE_MODEL_ID:
    evaluator_kwargs["judge_model"] = JUDGE_MODEL_ID
if TAGS:
    # Extended, not assigned, so the named tags below are added to the same list.
    evaluator_kwargs.setdefault("tags", []).extend(TAGS)
if RAG_CONFIGURATION is not None:
    evaluator_kwargs[RAG_SDK_FIELD] = RAG_CONFIGURATION
if LEADERBOARD_ARN:
    # Tags ride on the CreateJob request; the JobConfigDocument schema rejects
    # unknown top-level properties, so the tag never goes into build_config().
    evaluator_kwargs.setdefault("tags", []).append(
        {"Key": "sagemaker:leaderboard-arn", "Value": LEADERBOARD_ARN}
    )
if CUSTOMIZATION_TECHNIQUE:
    # Same transport as the leaderboard tag: it rides on the CreateJob request,
    # never in the JobConfigDocument. The service maps a recognized value to the
    # job's internal CustomizationTechnique and drops an unrecognized one.
    evaluator_kwargs.setdefault("tags", []).append(
        {"Key": "sagemaker:customization-technique", "Value": CUSTOMIZATION_TECHNIQUE}
    )
if PROJECT_ID and not re.fullmatch(r"[A-Za-z0-9](-*[A-Za-z0-9]){0,19}", PROJECT_ID):
    raise ValueError(
        "PROJECT_ID must be the active project's ProjectId (for example "
        "p-abc123def456), or \"\" with no active project; not %r." % (PROJECT_ID,)
    )
if PROJECT_ID:
    # Appended, not assigned, so the leaderboard tag above is kept.
    evaluator_kwargs.setdefault("tags", []).append(
        {"Key": "sagemaker:project-id", "Value": PROJECT_ID}
    )
if PROMPT_TEMPLATE_ARN:
    # Same transport again. The backend treats this tag as leaderboard metadata:
    # a value that is not a full account-scoped ARN is dropped without failing
    # the job, so a bare job id or prompt name here would submit cleanly and
    # silently lose the tag. Refuse it locally instead.
    if not re.fullmatch(r"arn:aws[a-z\-]*:[a-z0-9\-]+:[a-z0-9\-]*:[0-9]{12}:.+", PROMPT_TEMPLATE_ARN):
        raise ValueError(
            "PROMPT_TEMPLATE_ARN must be a full ARN (the optimized_prompt_uri of the PO run's "
            "prompt artifact entry), "
            "not %r. The service drops a malformed value instead of failing the job."
            % (PROMPT_TEMPLATE_ARN,)
        )
    evaluator_kwargs.setdefault("tags", []).append(
        {"Key": "sagemaker:prompt-template-arn", "Value": PROMPT_TEMPLATE_ARN}
    )
if DATASET_ARN and not re.fullmatch(
    r"arn:aws[a-z\-]*:sagemaker:[a-z0-9\-]+:[0-9]{12}:hub-content/[^/]+/DataSet/[^/]+/[0-9]+\.[0-9]+\.[0-9]+",
    DATASET_ARN,
):
    raise ValueError(
        "DATASET_ARN must be a versioned SageMaker hub-content DataSet ARN "
        "(arn:...:<account>:hub-content/<hub>/DataSet/<name>/<version>), not %r. "
        "Leave it \"\" to name the dataset by DATASET_S3_URI." % (DATASET_ARN,)
    )

# InferenceParams is a map of strings in the JobConfigDocument schema. Convert a
# number or bool to its string form; refuse anything else here, before a job is
# submitted, rather than send a document the service rejects.
if not isinstance(INFERENCE_PARAMS, dict):
    raise ValueError(
        "INFERENCE_PARAMS must be a dict literal such as {\"max_tokens\": 4096}, "
        "or {} for none; got %r." % (INFERENCE_PARAMS,)
    )
_inference_params = {}
for _name, _value in INFERENCE_PARAMS.items():
    if not isinstance(_name, str) or not _name:
        raise ValueError("INFERENCE_PARAMS names must be non-empty strings; got %r." % (_name,))
    if isinstance(_value, bool):
        _value = "true" if _value else "false"
    elif isinstance(_value, (int, float)):
        _value = str(_value)
    elif not isinstance(_value, str):
        raise ValueError(
            "INFERENCE_PARAMS[%r] must be a string, number or bool; got %r."
            % (_name, _value)
        )
    _inference_params[_name] = _value
INFERENCE_PARAMS = _inference_params

# MLflow tracking: the app and the named experiment, checked before anything is
# built. An SDK whose GenAIEvaluator declares mlflow_resource_arn and
# mlflow_experiment_name sends them as OutputDataConfig.MlflowConfig itself; on an
# older SDK, the build_config() wrapper below adds the same block.
if ":mlflow-app/" not in MLFLOW_APP_ARN:
    raise ValueError(
        "MLFLOW_APP_ARN must be a SageMaker MLflow App ARN "
        "(arn:...:mlflow-app/...), not %r. Set MLFLOW_APP_ARN to the ARN of "
        "the project's MLflow app, or of the app chosen for this evaluation "
        "(the SageMaker AI console lists them under MLflow)." % (MLFLOW_APP_ARN,)
    )
if not re.fullmatch(r"[-A-Za-z0-9_]{1,256}", MLFLOW_EXPERIMENT_NAME):
    raise ValueError(
        "MLFLOW_EXPERIMENT_NAME must be 1-256 letters, digits, '-' or '_', not %r. "
        "Set it to the experiment every evaluation in this comparison logs to; "
        "without one, each job gets an experiment of its own." % (MLFLOW_EXPERIMENT_NAME,)
    )
MLFLOW_SDK_FIELDS = ("mlflow_resource_arn", "mlflow_experiment_name")
_SDK_HAS_MLFLOW = all(name in _SDK_FIELDS for name in MLFLOW_SDK_FIELDS)
if _SDK_HAS_MLFLOW:
    evaluator_kwargs["mlflow_resource_arn"] = MLFLOW_APP_ARN
    evaluator_kwargs["mlflow_experiment_name"] = MLFLOW_EXPERIMENT_NAME

evaluator = EvaluatorClass(**evaluator_kwargs)

# Inject OutputDataConfig.MlflowConfig on an SDK without the MLflow fields, and the
# DataSet when DATASET_ARN is set, into the request the evaluator submits.
# evaluate() reads the instance's own build_config(), so wrapping it here works
# on whichever EvaluatorClass was picked above, with no second subclass. It is
# installed with object.__setattr__ because the SDK's pydantic GenAIEvaluator
# refuses a plain assignment to a public name that is not a declared field.
_evaluator_build_config = evaluator.build_config


def _build_config_for_api():
    """Return the evaluator's config with OutputDataConfig.MlflowConfig added
    when the SDK does not send it. An SDK that declares mlflow_resource_arn and
    mlflow_experiment_name already carries the app and the experiment, and its
    block is kept as built.

    With DATASET_ARN set, EvaluationDataset.DataSource names the DataSet
    (DatasetSource) instead of the S3 path; the sample count is kept. Once
    GenAIEvaluator accepts a DataSet ARN as dataset=, pass DATASET_ARN there
    instead.

    An older SDK's EvaluationDataset.SampleRecordCount moves to the root
    SamplingConfig.MaxRecords the API requires. Once GenAIEvaluator takes
    sampling_config, this move does nothing.

    With INFERENCE_PARAMS set, the candidate model carries them as
    InferenceParams. Once GenAIEvaluator declares an inference-params field,
    pass INFERENCE_PARAMS there instead."""
    config = dict(_evaluator_build_config())
    sampled = dict(config.get("EvaluationDataset") or {})
    if "SampleRecordCount" in sampled:
        count = sampled.pop("SampleRecordCount")
        if count is not None and "SamplingConfig" not in config:
            config["SamplingConfig"] = {"MaxRecords": count}
        config["EvaluationDataset"] = sampled
    if not _SDK_HAS_MLFLOW:
        output = dict(config.get("OutputDataConfig") or {})
        output["MlflowConfig"] = {
            "MlflowResourceArn": MLFLOW_APP_ARN,
            "MlflowExperimentName": MLFLOW_EXPERIMENT_NAME,
        }
        config["OutputDataConfig"] = output
    if DATASET_ARN:
        dataset = dict(config.get("EvaluationDataset") or {})
        dataset["DataSource"] = {"DatasetSource": {"DatasetArn": DATASET_ARN}}
        config["EvaluationDataset"] = dataset
    if INFERENCE_PARAMS:
        candidate = dict(config.get("EvaluationCandidate") or {})
        models = [dict(model) for model in candidate.get("Models") or []]
        if len(models) != 1:
            raise ValueError(
                "INFERENCE_PARAMS applies to the one candidate model, but the "
                "evaluator built %d." % len(models)
            )
        models[0]["InferenceParams"] = dict(INFERENCE_PARAMS)
        candidate["Models"] = models
        config["EvaluationCandidate"] = candidate
    return config


object.__setattr__(evaluator, "build_config", _build_config_for_api)
print(json.dumps(evaluator.build_config(), indent=2))

# Cell 3: Submit the job

# evaluate() mints the effective JobName, resolves the job-scoped output prefix
# under S3_OUTPUT, and returns the handle every later cell reads from. Treat the
# handle as the source of truth: recomputing those values here would drift from
# what the SDK actually submitted.
EXECUTION = evaluator.evaluate()
record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
           status="launched", arn=EXECUTION.job_arn, **RUN_LOG_FIELDS)
print("Evaluation job submitted.")

# Cell 4: Wait for completion

# wait() polls DescribeJob to a terminal JobStatus, raising on a terminal state
# that is not Completed and riding out throttles and server-side 5xx errors. The
# terminal vocabulary is Completed / Failed / Stopped / DeleteFailed — this API
# never reports the Pipeline value, so nothing here waits on it. An evaluation
# can run for hours, so the timeout is set well past any run rather than left at
# the SDK default; a timeout ends only the wait, never the job.
try:
    EXECUTION.wait(timeout_seconds=24 * 60 * 60)
except Exception:
    # A terminal status other than Completed is the job's result. A timeout or a
    # describe failure leaves the job running; the step that collects it records
    # the result.
    if EXECUTION.job_status in ("Failed", "Stopped", "DeleteFailed"):
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                   status="stopped" if EXECUTION.job_status == "Stopped" else "failed",
                   arn=EXECUTION.job_arn)
    raise
print("Evaluation completed")

# Cell 5: Fetch scores

# scores() reads the newest run-*/eval_results/_scores.json directly under this
# execution's own job-scoped prefix and flattens it to bare and task-prefixed
# metric names. It refuses to answer before the job reaches Completed, so Cell 4
# has to have run.
SCORES = EXECUTION.scores()
print("model_id: %s" % (MODEL_ID or ENDPOINT_ARN))
for metric, value in SCORES.items():
    print("  %-28s %s" % (metric, value))

# Cell 6: Evaluation criteria result

# run_summary() reads the newest run-*/eval_results/_run_summary_record.json the
# EvaluationCriteria v0.1.0 run wrote beside the scores, with the
# aws.sagemaker.evaluation. prefix removed from its keys. The verdict is PASS or
# FAIL from BenchmarkPassConditions, NOT_EVALUABLE when one of them could not be
# computed, and NONE for a criteria without BenchmarkPassConditions. A failing
# verdict does not fail the job, so read it rather than the job status.
RUN_SUMMARY = {}
RUN_SUMMARY_ERROR = ""
try:
    RUN_SUMMARY = EXECUTION.run_summary()
    if RUN_SUMMARY is None:
        raise FileNotFoundError(
            "The evaluation completed without a run-*/eval_results/_run_summary_record.json "
            "under its output prefix."
        )
except Exception as error:
    RUN_SUMMARY = {}
    RUN_SUMMARY_ERROR = "%s: %s" % (type(error).__name__, error)

verdict = RUN_SUMMARY.get("verdict")
total_samples = RUN_SUMMARY.get("samples.total") or 0
unevaluable_samples = RUN_SUMMARY.get("samples.not_evaluable") or 0
if not RUN_SUMMARY:
    criteria_status = "unavailable"
elif unevaluable_samples and unevaluable_samples >= total_samples:
    criteria_status = "unevaluable"
elif unevaluable_samples:
    criteria_status = "partially_unevaluable"
else:
    criteria_status = "evaluated"
print("criteria_status: %s" % criteria_status)
if RUN_SUMMARY_ERROR:
    print("criteria_error: %s" % RUN_SUMMARY_ERROR)
else:
    print("verdict: %s" % verdict)
    if RUN_SUMMARY.get("explanation"):
        print("explanation: %s" % RUN_SUMMARY["explanation"])
    print("samples: %s" % json.dumps({
        key[len("samples."):]: value for key, value in RUN_SUMMARY.items() if key.startswith("samples.")
    }, sort_keys=True))
    for prefix in ("metric.", "aggregation.", "benchmark_pass_condition."):
        for key in sorted(k for k in RUN_SUMMARY if k.startswith(prefix)):
            print("  %-40s %s" % (key, RUN_SUMMARY[key]))
if unevaluable_samples:
    # A sample is not evaluable when a PerSamplePassCondition cannot be computed
    # on it: a scorer failed on that sample, or an expression names a metric no
    # scorer emits, or one two scorers emit. Such a sample counts as neither
    # passed nor failed.
    print(
        "WARNING: the criteria could not decide %s of %s samples. Check that every "
        "name in the criteria's expressions is one of a scorer's OutputMetrics, and no "
        "name two scorers emit, and read the scorers' failures for those samples."
        % (unevaluable_samples, total_samples or "?")
    )

# Cell 7: Save manifest

from pathlib import Path

manifest_dir = Path(PROJECT_DIR) / "manifests"
manifest_dir.mkdir(parents=True, exist_ok=True)
manifest_path = manifest_dir / ("eval-%s.json" % EXECUTION.job_name)
MANIFEST = {
    # "backend" is the discriminator resume flows read: a GenAIEvaluation
    # manifest is described via DescribeJob, not the Pipeline APIs. job_name,
    # s3_output, region and endpoint_url are taken from the EXECUTION because
    # the SDK resolved them — the job-scoped output prefix in particular is not
    # the S3_OUTPUT value this template was configured with.
    "backend": "GenAIEvaluation",
    "job_arn": EXECUTION.job_arn,
    "job_name": EXECUTION.job_name,
    "schema_version": GENAI_EVALUATION_SCHEMA_VERSION,
    "s3_output": EXECUTION.s3_output_path,
    "region": EXECUTION.region or REGION,
    "transport": "sdk",
    "endpoint_url": EXECUTION.endpoint_url or "",
    # The job's whole-file scores from Cell 5, keyed by bare and task-prefixed metric name; no row is read.
    # Per-split scores come from a GapAnalysis job (gap-analysis/references/io-contract.md).
    "scores": SCORES,
    "criteria_verdict": verdict,
    "criteria_status": criteria_status,
    "criteria_unevaluable_samples": unevaluable_samples,
    "inference_provider": INFERENCE_PROVIDER,
    # The decoding settings as sent ({} when none), so evaluations are compared
    # only with others that ran under the same settings.
    "inference_params": INFERENCE_PARAMS,
    "mlflow_app_arn": MLFLOW_APP_ARN,
    # The experiment the run was logged to, which a later evaluation compared
    # with this one reuses.
    "mlflow_experiment_name": MLFLOW_EXPERIMENT_NAME,
    "project_id": PROJECT_ID,
    "criteria_error": RUN_SUMMARY_ERROR,
    # The prompt template this eval ran under ("" when not tied to one), as sent
    # on the sagemaker:prompt-template-arn tag.
    "prompt_template_arn": PROMPT_TEMPLATE_ARN,
    # The candidate and how it was scored, as submitted, so a later evaluation
    # of the same candidate (with retrieval, for example) is filled from here.
    "model_id": MODEL_ID,
    # The EULA acceptance this job was submitted with (always True here, since
    # Cell 2 refuses anything else): a later evaluation of the same model_id
    # reuses it instead of asking again.
    "accept_eula": ACCEPT_EULA,
    "input_model_package_arn": INPUT_MODEL_PACKAGE_ARN,
    "endpoint_arn": ENDPOINT_ARN,
    "criteria_arn": CRITERIA_ARN,
    "judge_model_id": JUDGE_MODEL_ID,
    "dataset_s3_uri": DATASET_S3_URI,
    "dataset_arn": DATASET_ARN,
    "sample_record_count": SAMPLE_RECORD_COUNT,
    "leaderboard_arn": LEADERBOARD_ARN,
    "customization_technique": CUSTOMIZATION_TECHNIQUE,
    "role_arn": ROLE_ARN,
}
if RAG_CONFIGURATION is not None:
    # The RagConfiguration block as submitted; absent for an evaluation without
    # retrieval.
    MANIFEST["rag_configuration"] = RAG_CONFIGURATION
manifest_path.write_text(json.dumps(MANIFEST, indent=2))
record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
           status="completed", arn=EXECUTION.job_arn, manifest=str(manifest_path))
print("Manifest saved under %s" % manifest_dir)

# Cell 8: Rebuild EXECUTION in a fresh session

# Shows the results of a job this session did not submit, for example after
# "Start it but don't wait". It sits last so a full run's cell numbers stay put.
# Notebook mode runs Cell 1, this cell, then Cells 5 and 6. Script mode writes
# a new script from those cells in that order. A session that ran Cell 3 skips
# this cell.
# The execution handle does not read the job-scoped output prefix back from the
# job, so Job.get supplies it from the job's config document.
if "EXECUTION" not in globals():
    if not EVALUATION_ARN or EVALUATION_ARN.startswith("["):
        raise ValueError(
            "EVALUATION_ARN is empty. Set it to the job ARN from the launch entry before running Cell 8."
        )
    from sagemaker.core import Attribution, set_attribution
    from sagemaker.core.resources import Job
    from sagemaker.train.evaluate import GenAIEvaluationExecution

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

    # The submitted name carries the "-<epoch>-<6 hex>" suffix JOB_NAME lacks.
    submitted_job_name = EVALUATION_ARN.rsplit("/", 1)[-1]
    job = Job.get(job_name=submitted_job_name, job_category="GenAIEvaluation", region=REGION)
    EXECUTION = GenAIEvaluationExecution(
        job_name=submitted_job_name,
        s3_output_path=json.loads(job.job_config_document)["OutputDataConfig"]["S3OutputPath"],
        region=REGION,
    ).refresh()
