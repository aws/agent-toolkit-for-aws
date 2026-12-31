# Cell 0 [markdown]: Record the Knowledge Base in the project's lineage
#
# Project lineage follows SageMaker resources only, so a Bedrock Knowledge Base
# that a RAG evaluation retrieves from never appears in the project on its own.
# This template wraps the Knowledge Base in a lineage Artifact (source URI: its
# ARN), associates it with the project's Context, and, when lineage has already
# recorded the evaluation job, with that job too. Lineage records an evaluation
# job as a trial component (named "<job name>-aws-job", source: the job ARN),
# not as an Artifact or a Context, so the job's end of the link is that trial
# component. Run it after the job is submitted, only when a project is active.
# Every call is idempotent: a re-run finds the Artifact and treats an existing
# association as done. A failure here never affects the evaluation job.
#
# Uses the SageMaker Python SDK only: the lineage classes (sagemaker.core.lineage)
# for the Artifact, the project Context and the associations, and
# sagemaker.core.resources.TrialComponent (get_all by source ARN, get by name)
# for the job's trial component. Requires the SDK from sdk-getting-started.
#
# IAM: see rag/overview.md § Prerequisites (ListTrialComponents is optional).

# Cell 1: Configuration

import sys

REGION = "[REGION]"
KNOWLEDGE_BASE_ARN = "[KNOWLEDGE_BASE_ARN]"
KNOWLEDGE_BASE_NAME = "[KNOWLEDGE_BASE_NAME]"
# The active project's ARN and the evaluation job's ARN (the launch run-log entry's arn).
PROJECT_ARN = "[PROJECT_ARN]"
EVAL_JOB_ARN = "[EVAL_JOB_ARN]"

# --- Run log ---
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

# Cell 2: Link the Knowledge Base to the project and the job

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session
from sagemaker.core.lineage.artifact import Artifact
from sagemaker.core.lineage.association import Association
from sagemaker.core.lineage.context import Context
from sagemaker.core.resources import TrialComponent

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

ARTIFACT_TYPE = "KnowledgeBase"


def _already_exists(error):
    details = error.response.get("Error", {}) if isinstance(error, ClientError) else {}
    return details.get("Code") == "ResourceInUse" or (
        details.get("Code") == "ValidationException"
        and "already exist" in details.get("Message", "").lower()
    )


def lineage_name(knowledge_base_arn):
    """An Artifact name from the Knowledge Base id: [a-zA-Z0-9](-*[a-zA-Z0-9]){0,119}."""
    return ("knowledge-base-%s" % knowledge_base_arn.rsplit("/", 1)[-1])[:120]


def ensure_artifact(session):
    """The ARN of the Knowledge Base's Artifact, created on the first run."""
    for summary in Artifact.list(source_uri=KNOWLEDGE_BASE_ARN, sagemaker_session=session):
        if summary.artifact_type == ARTIFACT_TYPE:
            return summary.artifact_arn
    return Artifact.create(
        artifact_name=lineage_name(KNOWLEDGE_BASE_ARN),
        source_uri=KNOWLEDGE_BASE_ARN,
        artifact_type=ARTIFACT_TYPE,
        properties={"name": KNOWLEDGE_BASE_NAME, "service": "bedrock"},
        sagemaker_session=session,
    ).artifact_arn


def newest_context(session, source_uri, context_type=None):
    """The newest lineage Context whose source is `source_uri` (of `context_type`
    when given), or None. ListContexts takes the source URI alone."""
    contexts = [
        c for c in Context.list(source_uri=source_uri, sagemaker_session=session)
        if context_type is None or c.context_type == context_type
    ]
    return max(contexts, key=lambda c: c.creation_time).context_arn if contexts else None


def _source_arn(component):
    source = getattr(component, "source", None)
    return getattr(source, "source_arn", None)


ACCESS_DENIED = ("AccessDenied", "AccessDeniedException")


def _error_code(error):
    return error.response.get("Error", {}).get("Code")


def job_trial_component(boto_session):
    """The ARN of the evaluation job's trial component, or None while lineage has
    not recorded the job yet. Looked up by source ARN, newest first; then by the
    name lineage gives it, "<job name>-aws-job", kept only when its source is this
    job. When ListTrialComponents is denied, only the lookup by name runs."""
    try:
        newest = next(iter(TrialComponent.get_all(
            source_arn=EVAL_JOB_ARN, sort_by="CreationTime", sort_order="Descending",
            session=boto_session, region=REGION,
        )), None)
    except ClientError as error:
        if _error_code(error) not in ACCESS_DENIED:
            raise
        newest = None
    if newest is not None:
        return newest.trial_component_arn
    try:
        component = TrialComponent.get(
            trial_component_name="%s-aws-job" % EVAL_JOB_ARN.rsplit("/", 1)[-1],
            session=boto_session, region=REGION,
        )
    except ClientError as error:
        if _error_code(error) == "ResourceNotFound":
            return None
        raise
    if _source_arn(component) == EVAL_JOB_ARN:
        return component.trial_component_arn
    return None


def associate(session, source_arn, destination_arn, association_type):
    try:
        Association.create(
            source_arn=source_arn, destination_arn=destination_arn,
            association_type=association_type, sagemaker_session=session,
        )
    except ClientError as error:
        if not _already_exists(error):
            raise


boto_session = boto3.Session(region_name=REGION)
session = Session(boto_session=boto_session)

LINKS = {}
try:
    artifact_arn = ensure_artifact(session)
    project_context = newest_context(session, PROJECT_ARN, "Project")
    if project_context:
        associate(session, artifact_arn, project_context, "AssociatedWith")
        LINKS["project"] = project_context
    else:
        print("WARNING: the project has no lineage Context yet; the Knowledge Base was not linked to it.")
    job_component = job_trial_component(boto_session)
    if job_component:
        associate(session, artifact_arn, job_component, "ContributedTo")
        LINKS["evaluation_job"] = job_component
    else:
        print("WARNING: lineage has not recorded the evaluation job yet; run this cell again later to link it.")
except (ClientError, BotoCoreError) as error:
    raise RuntimeError(
        "Recording the Knowledge Base in lineage failed (%s). The evaluation job is unaffected." % error
    ) from None

write_entry(PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
            status="recorded", arn=artifact_arn, source_uri=KNOWLEDGE_BASE_ARN,
            linked_to=sorted(LINKS))
print("Knowledge Base lineage artifact: %s (linked to: %s)" % (artifact_arn, ", ".join(sorted(LINKS)) or "nothing"))
