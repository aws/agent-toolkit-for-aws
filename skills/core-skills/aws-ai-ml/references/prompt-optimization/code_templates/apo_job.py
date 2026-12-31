# Cell 0 [markdown]: Prompt optimization run - PromptOptimizer (APO + held-out eval)
# =============================================================================
# Run one prompt optimization for one model-objective pair through the SageMaker
# Python SDK's PromptOptimizer (the PySDK contract). optimize() upserts the
# project's pipeline and starts one execution:
#   Prepare            checks the split and the target, builds APO's input file,
#                      publishes the initial prompt (Bedrock Prompt Management)
#   PromptOptimization runs the Bedrock APO job with the approved grader
#   Finalize           publishes the optimized prompt, writes results.json and
#                      the lineage (APO job Action, prompt Artifacts, project Context)
#   EvaluateInitial / EvaluateOptimized
#                      score the prompts on the held-out split with the project's
#                      evaluation criteria; the project leaderboard ingests them.
#                      [EVALUATION_MODE] picks both prompts, the optimized one
#                      only, or no held-out evaluation
#   Release            (deployed targets only) deletes the temporary endpoint once
#                      the run succeeds, unless [CLEANUP_AFTER_RUN] is False; a failed
#                      run keeps it, billing, so retry() can reuse it; overview.md
#                      Checkpoint 2 states when it is deleted
#
# The script is safe to re-run. [ACTION] picks what one run of it does:
#   launch_or_check (default) the first run starts the execution for [RUN_ID] and
#                      records the launch; every later run only checks it, through
#                      PromptOptimizationRun.from_arn, and records the result in the
#                      run log once the execution ends
#   preflight          only the template's own pre-launch checks (the target kind, the
#                      decoding settings, the APO rows' gold answers, the held-out
#                      file's shape and the train / held-out overlap); starts nothing.
#                      It also reads the pipeline and evaluation roles' policies for an
#                      explicit Deny of sagemaker:AddCandidate (the leaderboard write)
#                      and records the result for the launch card; a read failure is
#                      recorded as unknown and never blocks the launch
#   stop               run.stop(), after the user approved it at the stop checkpoint
#                      (overview.md, Checkpoint 7). The approval is used only once the
#                      run is terminal and, when the run deployed a temporary endpoint
#                      that cleanup_after_run lets it delete, that endpoint is gone;
#                      otherwise the script says the run is still stopping and the
#                      endpoint still billing, and a later run of it finishes the stop
#   retry / release    run.retry() / run.release(), after the user chose it at the
#                      failed-run checkpoint (overview.md, Checkpoint 6). release also
#                      deletes a Stopped run's endpoint, after its own approval at
#                      Checkpoint 6 (the stopped-run form)
# Each stop / retry / release approval is used once. Never loop here waiting; run
# the script again on a later turn.
#
# Notebook mode: split on `# Cell N:` markers. Script mode: fill [PLACEHOLDER]s.
#
# IAM the running role needs:
#   - sagemaker:CreatePipeline, UpdatePipeline, DescribePipeline,
#     StartPipelineExecution, DescribePipelineExecution, ListPipelineExecutionSteps,
#     ListPipelineParametersForExecution, RetryPipelineExecution,
#     StopPipelineExecution, AddTags
#   - sagemaker:ListProjects, DescribeProject  (optimize() resolves the p-... project
#     id to its project, and, with [LEADERBOARD_ARN] "", the project's leaderboard;
#     a denial raises at optimize())
#   - sagemaker:CreateArtifact, ListArtifacts, AddAssociation, DescribeContext,
#     ListContexts, AddTags  (the run's PipelineExecution node in the project's
#     lineage, written right after start(); a denial only logs a warning)
#   - sagemaker:DescribeJob, DescribeProcessingJob  (every check: the held-out scores
#     and the step outputs; without DescribeJob the SDK only warns and the held-out
#     scores are recorded empty)
#   - iam:PassRole on [PIPELINE_ROLE_ARN]
#   - preflight only, read-only: iam:ListRolePolicies, GetRolePolicy,
#     ListAttachedRolePolicies, GetPolicy, GetPolicyVersion on [PIPELINE_ROLE_ARN] and
#     [EVAL_ROLE_ARN] (the leaderboard-write check; a denial records unknown)
#   - s3:PutObject / GetObject under the session's default bucket; s3:GetObject on
#     [TRAIN_S3] and [HELDOUT_S3]
#   - sagemaker:DescribeEndpoint, ListInferenceComponents  (SageMaker targets)
#   - hub-model targets: optimize() resolves the hosting config in this process with
#     ModelBuilder.build() (a throwaway Model it deletes again) and checks its context
#     window: sagemaker:CreateModel, DescribeModel, DeleteModel; iam:PassRole on
#     [DEPLOY_ROLE_ARN] ([PIPELINE_ROLE_ARN] when it is ""); sagemaker:DescribeHubContent
#     (the EULA check; a denial only skips it). The 24-hour sweep of a deploying run
#     is best-effort (a denial only skips it): sagemaker:ListEndpoints, ListTags,
#     DescribePipelineExecution, ListPipelineParametersForExecution, DeleteEndpoint,
#     DeleteEndpointConfig, DeleteModel
#   - stop: sagemaker:StopJob; bedrock:GetAdvancedPromptOptimizationJob,
#     ListAdvancedPromptOptimizationJobs, StopAdvancedPromptOptimizationJob. stop and
#     release: sagemaker:ListTags, DescribeEndpoint, DeleteEndpoint,
#     DeleteEndpointConfig, DeleteModel, DeleteInferenceComponent (release deletes
#     only what the run deployed)
# [PIPELINE_ROLE_ARN] runs the pipeline steps, and APO calls the target and the
# grader as that role. APO runs with the caller's credentials, which inside the
# pipeline is the PromptOptimization step running as [PIPELINE_ROLE_ARN]; it does
# NOT need a bedrock.amazonaws.com trust principal. The role needs:
#   - bedrock:CreateAdvancedPromptOptimizationJob, GetAdvancedPromptOptimizationJob,
#     StopAdvancedPromptOptimizationJob; bedrock:InvokeModel on the target model
#     (a Bedrock target), the APO optimizer and the judge models
#   - sagemaker:InvokeEndpoint on the target (a SageMaker target);
#     lambda:InvokeFunction and lambda:GetFunction on [GRADER_LAMBDA_ARN] (the
#     execution-role policies grant them on function names containing SageMaker;
#     references/programmatic-grader.md owns the grader's name and tag rules)
#   - bedrock:CreatePrompt, CreatePromptVersion, TagResource  (Prompt Management)
#   - sagemaker:CreateJob, DescribeJob, StopJob; iam:PassRole on [EVAL_ROLE_ARN]
#   - sagemaker:CreateAction, DescribeAction, CreateArtifact, ListArtifacts,
#     AddAssociation, DescribeContext, ListContexts, AddTags  (lineage, written by
#     Finalize; AddTags because it tags the Action and Artifacts it creates);
#     ListPipelineExecutionSteps  (Finalize links the PromptOptimization step's job
#     to the APO job; a denial skips only that edge)
#   - s3 read/write under the run prefix, s3:GetObject on the split files
#
# Placeholders (documented in ../overview.md):
#   [REGION]          AWS region, e.g. us-west-2; the run's SageMaker session is built
#                     in it, so the pipeline, endpoint and APO job run there
#   [PROJECT_DIR]     project dir whose run-log.jsonl records the run ("." if none)
#   [RUN_LOG_WRITER_DIR], [RUN_LOG_STEP], [RUN_LOG_ITERATION]  the run-log writer
#                     placeholders (../../directory-management/overview.md, Run Log)
#   [ACTION]          "launch_or_check" (default), "preflight", "stop", "retry" or
#                     "release" (what one run of the script does, above)
#   [PROJECT_ID]      active project id, required; names the pipeline and tags every
#                     resource
#   [LEADERBOARD_ARN] project leaderboard ARN ("" = the project's own leaderboard)
#   [MLFLOW_APP_ARN]  the project's MLflow app ARN
#   [RUN_ID]          the skill run id, po-<8 hex>; one per model-objective pair.
#                     Sent as the `po-run-id` tag; run-log lookups key on it. The
#                     SDK run id (sdk_run_id in the run log) is minted by the SDK and
#                     is informational only
#   [OBJECTIVE_DECISION_ID] run-log decision entry for the approved objective set
#   [LAUNCH_APPROVAL_ID] run-log approval entry for this launch configuration
#   [MODEL_INDEX], [OBJECTIVE_INDEX] indexes into the recorded model/objective lists
#   [GRADER_REFERENCE_ID] prepared grader artifact entry named by the approval
#   [MODEL_ID]        the target: a Bedrock model id / inference profile; for an
#                     existing SageMaker endpoint, the endpoint ARN (run-log match
#                     only; [ENDPOINT_NAME] picks the endpoint); for a JumpStart hub
#                     model, its hub-content ARN (the run deploys a temporary
#                     endpoint and releases it when the run succeeds). A model
#                     package ARN is refused: it has no validated workflow in this
#                     reference
#   [ENDPOINT_NAME]   the existing SageMaker endpoint; required for every endpoint
#                     target, since only it selects from_endpoint ("" otherwise)
#   [BASE_MODEL_ID]   for an endpoint target, the hub model id it serves (e.g.
#                     huggingface-reasoning-qwen3-4b), sent as the eval jobs'
#                     sagemaker:base-model-id tag for the leaderboard; "" when unknown,
#                     and "" for hub and Bedrock targets (the SDK derives it)
#   [INFERENCE_COMPONENT_NAME] the inference component on [ENDPOINT_NAME], only when
#                     the endpoint hosts two or more components; "" otherwise (the
#                     SDK picks a single component itself and refuses a name for an
#                     endpoint with one component or none)
#   [ACCEPT_EULA]     True only when the user explicitly accepted a gated hub
#                     model's EULA in the conversation, at a checkpoint before the
#                     spend checkpoint (../../../SKILL.md, Checkpoints; the flow in
#                     ../../finetuning/overview.md, "4. EULA review and
#                     acceptance"). Never set True without that acceptance
#   [DEPLOY_INSTANCE_TYPE]  instance type for a hub-model target ("" = SDK default)
#   [DEPLOY_CONFIG_NAME]  JumpStart hosting config for a hub-model target's endpoint
#                     ("" = the Hub's top-ranked config). Sent as hosting_config_name
#                     only when set, so an SDK without that argument runs a ""
#   [DEPLOY_ROLE_ARN] execution role for a hub-model target's endpoint ("" = pipeline role)
#   [CLEANUP_AFTER_RUN] True (default): Release deletes a hub-model target's
#                     temporary endpoint when the run succeeds. False: keep it after
#                     success too, billing until the user deletes it; the result
#                     entry records the kept endpoint's name. A bare bool
#   [TEMPERATURE], [MAX_TOKENS]  decoding settings, bare Python values, copied from
#                     the step-6 evaluation job's EvaluationCandidate InferenceParams
#                     (`temperature`; `max_tokens` or `max_new_tokens`); None when step 6
#                     set none, which leaves each to the SDK and sends no key, as step 6
#                     did. A set value goes to APO, the pre-flight and the eval jobs.
#                     APO's own optimizer defaults (8192 / 0) never reach the eval jobs.
#                     TEMPERATURE is a number in [0, 1]; MAX_TOKENS a positive int.
#                     A hub-model target needs a served context window of at least
#                     MAX_TOKENS (8192 when None) + 4096 tokens: optimize() refuses
#                     a smaller one before anything is created
#   [BASELINE_PROMPT] the baseline prompt, with one {{query}} placeholder (the
#                     placeholder names the dataset column it reads)
#   [TRAIN_S3]        the APO rows file (about 100 converted rows with `query` and a
#                     non-empty `response`), from the train set or carved from the
#                     eval set (overview.md, "Optimization and held-out rows"). Read
#                     whole and passed inline, capped at 100 rows
#   [TRAIN_VERSION]   the APO rows' DataSet version ARN, recorded in the launch entry
#                     and passed as the task's dataset_arn, for lineage only (the
#                     DataSet -> APO job edge); never sent as the dataset ("" if none)
#   [HELDOUT_S3]      the held-out file the step-6 evaluation scored (flat `query` /
#                     `response` rows). Required whenever a held-out evaluation runs,
#                     also with [HELDOUT_VERSION], so the preflight can check it. Read
#                     whole into memory, so keep it under 50 MB
#   [HELDOUT_VERSION] the held-out DataSet version ARN, sent to the held-out
#                     evaluation instead of [HELDOUT_S3] ("" to send [HELDOUT_S3])
#   [EVAL_CRITERIA_ARN]  the project's active evaluation criteria (Hub JsonDoc ARN)
#   [GRADER_METRIC]   the approved metric or deterministic-composite objective label
#   [GRADER_LAMBDA_ARN]  the validated APO grader Lambda ARN ("" on the judge path)
#   [JUDGE_RUBRIC_FILE]  the objective's rubric file ("" on the Lambda path)
#   [JUDGE_MODEL_ID]  APO judge model on the judge path ("" on the Lambda path)
#   [EVAL_JUDGE_MODEL_ID]  judge for a built-in LLM-as-Judge criterion in the
#                     held-out eval ("" for a Custom Scorer criterion)
#   [EVALUATION_MODE] the recorded held-out evaluation choice: "optimized_only"
#                     (the default when the parity check passes), "both" (initial
#                     and optimized), or "none"
#   [PIPELINE_ROLE_ARN]  SageMaker execution role for the pipeline steps
#   [EVAL_ROLE_ARN]   role the held-out GenAIEvaluation jobs assume
# =============================================================================

# Cell 1: Configuration (fill these in)
# -----------------------------------------------------------------------------
# %pip install --upgrade 'sagemaker>=3.31.0,<4.0' boto3 -q  # NOTEBOOK_ONLY
# The floor is the first SageMaker Python SDK release with sagemaker.train.prompt_optimization.
import hashlib, json, os, random, re, sys
from pathlib import Path

import boto3
from sagemaker.core import Attribution, set_attribution

# Every execution path (the launch and every later check) is attributed.
set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

REGION = "[REGION]"
PROJECT_DIR = "[PROJECT_DIR]"
PROJECT_ID = "[PROJECT_ID]"
LEADERBOARD_ARN = "[LEADERBOARD_ARN]"
MLFLOW_APP_ARN = "[MLFLOW_APP_ARN]"
RUN_ID = "[RUN_ID]"
OBJECTIVE_DECISION_ID = "[OBJECTIVE_DECISION_ID]"
LAUNCH_APPROVAL_ID = "[LAUNCH_APPROVAL_ID]"
MODEL_INDEX = [MODEL_INDEX]
OBJECTIVE_INDEX = [OBJECTIVE_INDEX]
GRADER_REFERENCE_ID = "[GRADER_REFERENCE_ID]"
MODEL_ID = "[MODEL_ID]"
ENDPOINT_NAME = "[ENDPOINT_NAME]"
BASE_MODEL_ID = "[BASE_MODEL_ID]"
INFERENCE_COMPONENT_NAME = "[INFERENCE_COMPONENT_NAME]"
ACCEPT_EULA = [ACCEPT_EULA]
DEPLOY_INSTANCE_TYPE = "[DEPLOY_INSTANCE_TYPE]"
DEPLOY_CONFIG_NAME = "[DEPLOY_CONFIG_NAME]"
DEPLOY_ROLE_ARN = "[DEPLOY_ROLE_ARN]"
CLEANUP_AFTER_RUN = [CLEANUP_AFTER_RUN]
BASELINE_PROMPT = """[BASELINE_PROMPT]"""
TRAIN_S3 = "[TRAIN_S3]"
TRAIN_VERSION = "[TRAIN_VERSION]"  # lineage only: recorded and passed as dataset_arn
HELDOUT_S3 = "[HELDOUT_S3]"
HELDOUT_VERSION = "[HELDOUT_VERSION]"
EVAL_CRITERIA_ARN = "[EVAL_CRITERIA_ARN]"
GRADER_METRIC = "[GRADER_METRIC]"
GRADER_LAMBDA_ARN = "[GRADER_LAMBDA_ARN]"
JUDGE_RUBRIC_FILE = "[JUDGE_RUBRIC_FILE]"
JUDGE_MODEL_ID = "[JUDGE_MODEL_ID]"
EVAL_JUDGE_MODEL_ID = "[EVAL_JUDGE_MODEL_ID]"
EVALUATION_MODE = "[EVALUATION_MODE]"
PIPELINE_ROLE_ARN = "[PIPELINE_ROLE_ARN]"
EVAL_ROLE_ARN = "[EVAL_ROLE_ARN]"
TEMPERATURE = [TEMPERATURE]  # None = the SDK default; step 6's temperature when it set one
MAX_TOKENS = [MAX_TOKENS]  # None = the SDK default; step 6's max_tokens when it set one
ACTION = "[ACTION]"  # "launch_or_check" unless the user approved stop / retry / release

ACTIONS = ("launch_or_check", "preflight", "stop", "retry", "release")
RUN_ACTIONS = ("stop", "retry", "release")
if ACTION not in ACTIONS:
    raise ValueError(f"ACTION must be one of {ACTIONS}, got {ACTION!r}")
if not PROJECT_ID.strip():
    raise ValueError("PROJECT_ID is required: fill [PROJECT_ID] with the active project id "
                     "(p-...). The run's pipeline, tags, lineage and leaderboard need it.")

# APO takes at most 100 optimization rows; a larger train split is sampled with a
# seed fixed by RUN_ID, so every re-run of this script sends the same rows.
APO_MAX_ROWS = 100
REFERENCE_FIELD = "response"

# Run log: the run-log writer records the launch, the result, and the optimized prompt
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]
sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import latest_entry, read_entries, record_job, resolve_project_dir, write_entry

EVALUATION_MODES = ("both", "optimized_only", "none")

PIPELINE_TO_RUN_LOG_STATUS = {"Succeeded": "completed", "Failed": "failed",
                              "Stopped": "stopped"}

# Run-log steps of the stop / retry / release paths. The agent records the user's
# answer (the stop approval, the failed-run decision); the script records that it
# acted on it, so one answer is acted on once.
STOP_APPROVAL_STEP = "stop-prompt-optimization-run"
FAILED_RUN_ACTION_STEP = "select-failed-run-action"
RELEASE_STOPPED_STEP = "release-stopped-prompt-optimization-run"
APPLIED_ACTION_STEP = "apply-prompt-optimization-run-action"
# The preflight's leaderboard-write check, one analysis entry per run id; the launch
# card reads it (scripts/render_launch_checkpoint.py).
LEADERBOARD_ACCESS_STEP = "check-prompt-optimization-leaderboard-access"
LEADERBOARD_ACTION = "sagemaker:AddCandidate"

# The SDK's model package ARN form (from_model_package); this workflow does not run it.
MODEL_PACKAGE_ARN_RE = re.compile(r"^arn:aws[a-z-]*:sagemaker:[^:]+:\d{12}:model-package/.+$")

# Cell 2: Helpers
# -----------------------------------------------------------------------------
def jsonl_rows(s3_uri):
    # A split file's rows. Reads the whole object into memory: the split must be small
    # (under 50 MB).
    bucket, _, key = s3_uri[len("s3://"):].partition("/")
    body = boto3.client("s3", region_name=REGION).get_object(Bucket=bucket, Key=key)["Body"].read()
    return [json.loads(line) for line in body.decode("utf-8").splitlines() if line.strip()]


def optimization_rows():
    # The APO rows file ([TRAIN_S3]), each row with the prompt's placeholder column and
    # the gold answer. At most APO_MAX_ROWS, sampled reproducibly when the file is
    # larger: a ratio split gives about 100 rows, not exactly 100.
    rows = jsonl_rows(TRAIN_S3)
    if len(rows) > APO_MAX_ROWS:
        rows = random.Random(RUN_ID).sample(rows, APO_MAX_ROWS)
    return rows


def normalized_query(text):
    # The overlap key, the same as scripts/drop_eval_overlap.py: stripped, lowercased,
    # every whitespace run collapsed to one space.
    import re

    return re.sub(r"\s+", " ", str(text).strip().lower())


def heldout_overlap(rows, heldout_rows):
    # The optimization rows' `query` values that are also a held-out row's `query`,
    # compared after normalization, so a near-repeat counts too (the SDK refuses an
    # exact one). A leaked held-out row inflates the held-out gain.
    heldout_keys = {normalized_query(row["query"]) for row in heldout_rows
                    if row.get("query") is not None}
    return sorted({row.get("query") for row in rows if row.get("query") is not None
                   and normalized_query(row["query"]) in heldout_keys}, key=str)


def check_apo_rows(rows):
    # Every APO row fills {{query}} and carries a non-empty gold `response`: APO gets
    # no referenceResponse for a row without one, and the grader then scores it blind.
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or not isinstance(row.get("query"), str) \
                or not row["query"].strip():
            raise ValueError(f"APO row {number} of {TRAIN_S3} has no non-empty string `query`; "
                             "convert the APO rows with the recorded step-5 transformation spec")
        gold = row.get(REFERENCE_FIELD)
        if not isinstance(gold, str) or not gold.strip():
            raise ValueError(f"APO row {number} of {TRAIN_S3} has no non-empty `response`; "
                             "drop or fix it before the launch card")


def check_heldout_shape(heldout_rows):
    # The SDK re-renders each held-out row from its `query`, so the file must be flat
    # {query, response} rows; a `messages` (chat or Nova) file fails inside the run.
    if not heldout_rows:
        raise ValueError(f"the held-out file {HELDOUT_S3} has no rows")
    for number, row in enumerate(heldout_rows, start=1):
        if not isinstance(row, dict) or "messages" in row \
                or not isinstance(row.get("query"), str) or not row["query"].strip() \
                or not isinstance(row.get(REFERENCE_FIELD), str):
            raise ValueError(f"held-out row {number} of {HELDOUT_S3} is not a flat "
                             "{query, response} row; use the flat step-6 evaluation file "
                             "(overview.md, Optimization and held-out rows)")


def train_scores(results):
    # APO's own score for the initial vs the optimized prompt on the optimization rows.
    prompt = results.optimized_prompt
    return {"initial": prompt.apo_initial_score, "optimized": prompt.apo_train_score}


def heldout_scores(scores):
    # The held-out eval: the criteria score and pass rate for each prompt.
    return {key: {"score": (value or {}).get("quality"), "pass_rate": (value or {}).get("pass_rate"),
                  "passed": (value or {}).get("passed"), "rows": (value or {}).get("n")}
            for key, value in (scores or {}).items()}


def judge_rubric():
    # The rubric file holds only the judge instructions. A built-in rubric file
    # (references/builtin-judge-rubrics/<metric>.md) starts with YAML frontmatter; drop it.
    text = Path(JUDGE_RUBRIC_FILE).read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        text = parts[2] if len(parts) == 3 else text
    return text.strip()


def require_run_log_entry(entry_id, kind, step, status):
    if not entry_id:
        raise ValueError(f"run-log entry id missing (kind={kind}, step={step})")
    entries = read_entries(PROJECT_DIR, id=entry_id)
    if len(entries) != 1:
        raise ValueError(f"run-log entry not found: {entry_id}")
    entry = entries[0]
    expected = (kind, step, status)
    actual = (entry.get("kind"), entry.get("step"), entry.get("status"))
    if actual != expected:
        raise ValueError(f"run-log entry {entry_id} is {actual}, expected {expected}")
    return entry


def validate_baseline_prompt():
    # BASELINE_PROMPT must be the exact text of the recorded baseline decision (the
    # eval-criteria system prompt plus {{query}}, overview.md "Baseline prompt"): its
    # SHA-256 over the UTF-8 bytes, unnormalized, equals the decision's prompt_sha256.
    decisions = read_entries(PROJECT_DIR, kind="decision",
                             step="select-prompt-optimization-baseline", status="selected")
    if not decisions:
        raise ValueError("no selected select-prompt-optimization-baseline decision in the "
                         "run log; record the baseline prompt first (overview.md, Baseline prompt)")
    recorded = decisions[-1].get("prompt_sha256")
    actual = hashlib.sha256(BASELINE_PROMPT.encode("utf-8")).hexdigest()
    if recorded != actual:
        raise ValueError(f"BASELINE_PROMPT differs from the approved baseline decision "
                         f"{decisions[-1].get('id')} (prompt_sha256 {recorded}, filled "
                         f"prompt {actual}); fill [BASELINE_PROMPT] with the approved text "
                         "exactly, or record the baseline prompt again")


def validate_launch_approval():
    objective_decision = require_run_log_entry(
        OBJECTIVE_DECISION_ID, "decision", "select-prompt-optimization-objectives", "selected"
    )
    approval = require_run_log_entry(
        LAUNCH_APPROVAL_ID, "approval", "optimize-prompt", "approved"
    )
    if approval.get("objective_decision") != OBJECTIVE_DECISION_ID:
        raise ValueError("launch approval names a different objective decision")
    if approval.get("evaluation_mode") != EVALUATION_MODE:
        raise ValueError("EVALUATION_MODE differs from the launch approval")

    model_decision = require_run_log_entry(
        objective_decision.get("model_decision"),
        "decision", "select-prompt-optimization-models", "selected",
    )
    try:
        model = model_decision["candidates"][int(MODEL_INDEX)]
        objective = objective_decision["objectives"][int(OBJECTIVE_INDEX)]
    except (IndexError, KeyError, TypeError):
        raise ValueError("model or objective index is not present in the recorded decisions")

    if model.get("model_id") != MODEL_ID:
        raise ValueError("MODEL_ID differs from the recorded model decision")
    validate_baseline_prompt()
    if objective.get("label") != GRADER_METRIC:
        raise ValueError("GRADER_METRIC differs from the recorded objective decision")
    for metric in objective.get("metrics") or []:
        # Each run-log weight is a JSON number; a string such as "0.75" is refused.
        weight = metric.get("weight")
        if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                or weight != weight or weight < 0 or weight == float("inf")):
            raise ValueError(f"objective metric {metric.get('name')!r} weight must be a "
                             f"non-negative JSON number, got {weight!r}; record the "
                             "objective decision again")
    expected_kind = "lambda" if GRADER_LAMBDA_ARN else "judge"
    if objective.get("grader_kind") != expected_kind:
        raise ValueError("grader kind differs from the recorded objective decision")

    if expected_kind == "lambda":
        grader = require_run_log_entry(
            GRADER_REFERENCE_ID, "artifact", "deploy-apo-grader", "deployed"
        )
        deployment_approval = require_run_log_entry(
            grader.get("deployment_approval"), "approval", "deploy-apo-grader", "approved"
        )
        if (
            deployment_approval.get("objective_decision") != OBJECTIVE_DECISION_ID
            or deployment_approval.get("objective_index") != OBJECTIVE_INDEX
        ):
            raise ValueError("grader artifact belongs to a different objective")
        if grader.get("arn") != GRADER_LAMBDA_ARN:
            raise ValueError("GRADER_LAMBDA_ARN differs from the recorded grader artifact")
    else:
        grader = require_run_log_entry(
            GRADER_REFERENCE_ID, "artifact", "prepare-apo-judge-rubric", "created"
        )
        if (
            grader.get("objective_decision") != OBJECTIVE_DECISION_ID
            or grader.get("objective_index") != OBJECTIVE_INDEX
        ):
            raise ValueError("grader artifact belongs to a different objective")
        project_root = Path(resolve_project_dir(PROJECT_DIR))
        recorded_path = Path(project_root, grader.get("path") or "").resolve()
        configured_path = Path(JUDGE_RUBRIC_FILE)
        if not configured_path.is_absolute():
            configured_path = Path(project_root, configured_path)
        if recorded_path != configured_path.resolve():
            raise ValueError("JUDGE_RUBRIC_FILE differs from the recorded grader artifact")
        rubric_sha256 = hashlib.sha256(judge_rubric().encode("utf-8")).hexdigest()
        if grader.get("sha256") != rubric_sha256:
            raise ValueError("judge rubric differs from the recorded grader artifact")

    approved = any(
        item.get("model_index") == MODEL_INDEX
        and item.get("objective_index") == OBJECTIVE_INDEX
        and item.get("run_id") == RUN_ID
        and item.get("grader_ref") == GRADER_REFERENCE_ID
        for item in (approval.get("runs") or [])
    )
    if not approved:
        raise ValueError("this model-objective run is not present in the launch approval")




_SESSION = []


def sagemaker_session():
    # One SageMaker session in [REGION] for this script, handed to PromptOptimizer and
    # PromptOptimizationRun.from_arn so the run never lands in the environment's
    # default region instead.
    if not _SESSION:
        from sagemaker.core.helper.session_helper import Session

        _SESSION.append(Session(boto_session=boto3.Session(region_name=REGION)))
    return _SESSION[0]


def refuse_unsupported_target():
    # A model package ARN would otherwise reach from_bedrock_model, which raises at
    # once for any non-Bedrock ARN, with a message that names from_model_package; this
    # workflow does not run from_model_package. Checkpoint 1 refuses it, and so does
    # the template, with the alternatives.
    if MODEL_PACKAGE_ARN_RE.match(MODEL_ID):
        raise ValueError(f"Optimizing a prompt for a SageMaker model package does not have a "
                         f"validated workflow in this reference. MODEL_ID {MODEL_ID} is a "
                         "model package ARN; deploy it to an endpoint and use the endpoint "
                         "target, or choose a Bedrock model or a JumpStart hub model at "
                         "Checkpoint 1.")


def check_decoding():
    # [TEMPERATURE] / [MAX_TOKENS]: None leaves each to the SDK; a set value is sent.
    if TEMPERATURE is not None and (isinstance(TEMPERATURE, bool)
                                    or not isinstance(TEMPERATURE, (int, float))
                                    or not 0 <= TEMPERATURE <= 1):
        # The SDK's own rule (temperature in [0, 1]); a NaN fails the comparison too.
        raise ValueError(f"TEMPERATURE must be None or a number in [0, 1], got {TEMPERATURE!r}")
    if MAX_TOKENS is not None and (isinstance(MAX_TOKENS, bool)
                                   or not isinstance(MAX_TOKENS, int) or MAX_TOKENS < 1):
        raise ValueError(f"MAX_TOKENS must be None or a positive integer, got {MAX_TOKENS!r}")


def preflight():
    # The template's own pre-launch checks; return the optimization rows. A train row
    # that is also a held-out row blocks the run: the SDK refuses it at optimize()
    # (contract_rules), so stop here, before the launch card, with the fix. The check
    # runs whenever a held-out evaluation runs, whichever held-out source it is sent:
    # [HELDOUT_S3] is required for it, also when [HELDOUT_VERSION] is set.
    refuse_unsupported_target()
    check_decoding()
    rows = optimization_rows()
    check_apo_rows(rows)
    if EVALUATION_MODE != "none":
        if not HELDOUT_S3:
            raise ValueError("HELDOUT_S3 is empty: fill it with the held-out file the step-6 "
                             "evaluation scored (the S3 file behind [HELDOUT_VERSION] when "
                             "that is set), so the shape and overlap checks can run")
        heldout_rows = jsonl_rows(HELDOUT_S3)
        check_heldout_shape(heldout_rows)
        overlap = heldout_overlap(rows, heldout_rows)
        if overlap:
            raise ValueError(f"{len(overlap)} optimization row queries also appear in the "
                             f"held-out file {HELDOUT_S3} (for example {overlap[0]!r}); the "
                             "SDK refuses a run whose held-out rows are not held out. Re-split "
                             "the dataset so the two files are disjoint (drop the repeats with "
                             "scripts/drop_eval_overlap.py first), then run the preflight "
                             "again.")
    return rows


def _iam_pages(call, key, **kwargs):
    # Every item of a paginated IAM list call (IsTruncated / Marker).
    items, marker = [], None
    while True:
        page = call(**kwargs, **({"Marker": marker} if marker else {}))
        items += page.get(key) or []
        if not page.get("IsTruncated"):
            return items
        marker = page.get("Marker")


def _covers(patterns, action):
    # An IAM Action / NotAction value (a string or a list, with * and ? wildcards)
    # matches `action`, case-insensitively as IAM compares actions.
    import fnmatch

    if isinstance(patterns, str):
        patterns = [patterns]
    return any(fnmatch.fnmatchcase(action.lower(), str(p).lower()) for p in patterns or [])


def denying_statements(document, action=None):
    # The Deny statements of one policy document that cover `action` (default
    # sagemaker:AddCandidate). GetRolePolicy can return the document URL-encoded;
    # boto3 usually decodes it.
    from urllib.parse import unquote

    action = action or LEADERBOARD_ACTION
    if isinstance(document, str):
        document = json.loads(unquote(document))
    statements = document.get("Statement") or []
    if isinstance(statements, dict):
        statements = [statements]
    found = []
    for statement in statements:
        if statement.get("Effect") != "Deny":
            continue
        if "Action" in statement:
            hit = _covers(statement["Action"], action)
        else:
            hit = "NotAction" in statement and not _covers(statement["NotAction"], action)
        if hit:
            found.append(statement)
    return found


def leaderboard_roles():
    # The roles that write the held-out results to the leaderboard.
    return list(dict.fromkeys(r for r in (PIPELINE_ROLE_ARN, EVAL_ROLE_ARN) if r))


def leaderboard_access(roles, iam=None):
    # Whether an explicit Deny of sagemaker:AddCandidate in the roles' inline or attached
    # policies blocks the leaderboard write: (status, denied_by, notes). status is
    # "denied", "not_denied" or "unknown". A policy that cannot be read, or a Deny that
    # applies only under a Condition, is "unknown", never a blocker: the run still
    # records its scores in the run results.
    denied_by, conditional, notes = [], [], []
    try:
        iam = iam or boto3.client("iam", region_name=REGION)
        for role_arn in roles:
            role = role_arn.rsplit("/", 1)[-1]
            documents = []
            for name in _iam_pages(iam.list_role_policies, "PolicyNames", RoleName=role):
                documents.append((f"{role}/{name}", iam.get_role_policy(
                    RoleName=role, PolicyName=name)["PolicyDocument"]))
            for attached in _iam_pages(iam.list_attached_role_policies, "AttachedPolicies",
                                       RoleName=role):
                arn = attached["PolicyArn"]
                version = iam.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
                documents.append((f"{role}/{attached.get('PolicyName') or arn}",
                                  iam.get_policy_version(PolicyArn=arn, VersionId=version)
                                  ["PolicyVersion"]["Document"]))
            for label, document in documents:
                for statement in denying_statements(document):
                    sid = f"{label}:{statement['Sid']}" if statement.get("Sid") else label
                    (conditional if statement.get("Condition") else denied_by).append(sid)
    except Exception as exc:  # any read failure: unknown, never a blocker
        notes.append(f"could not read the role policies: {type(exc).__name__}: {exc}")
    if conditional:
        notes.append("a Deny with a Condition covers the action: " + ", ".join(conditional))
    if denied_by:
        return "denied", denied_by, notes
    return ("unknown" if notes else "not_denied"), [], notes


def record_leaderboard_access():
    # One analysis entry per run id, which the launch card reads.
    roles = leaderboard_roles()
    status, denied_by, notes = leaderboard_access(roles)
    write_entry(PROJECT_DIR, kind="analysis", step=LEADERBOARD_ACCESS_STEP,
                iteration=RUN_LOG_ITERATION, status=status, run_id=RUN_ID,
                action=LEADERBOARD_ACTION, roles=roles, denied_by=denied_by, notes=notes)
    return status, denied_by, notes


def require_action_approval(run_status):
    # The user's recorded answer for this ACTION on this RUN_ID that no applied entry names.
    # A release of a Stopped run needs its own approval (Checkpoint 6, the stopped-run
    # form); a retry or a release of a Failed run needs the failed-run decision.
    stopped_release = ACTION == "release" and run_status == "Stopped"
    if ACTION == "stop":
        entries = read_entries(PROJECT_DIR, kind="approval", step=STOP_APPROVAL_STEP,
                               status="approved", run_id=RUN_ID)
        ask = "ask the stop checkpoint (overview.md, Checkpoint 7)"
    elif stopped_release:
        entries = read_entries(PROJECT_DIR, kind="approval", step=RELEASE_STOPPED_STEP,
                               status="approved", run_id=RUN_ID)
        ask = "ask the stopped-run form of the failed-run checkpoint (overview.md, Checkpoint 6)"
    else:
        entries = read_entries(PROJECT_DIR, kind="decision", step=FAILED_RUN_ACTION_STEP,
                               status="selected", run_id=RUN_ID)
        ask = "ask the failed-run checkpoint (overview.md, Checkpoint 6)"
    if not entries:
        raise ValueError(f"no recorded approval to {ACTION} run {RUN_ID}; {ask}")
    answer = entries[-1]
    if ACTION != "stop" and not stopped_release and answer.get("action") != ACTION:
        raise ValueError(f"the latest failed-run decision {answer.get('id')} for {RUN_ID} is "
                         f"{answer.get('action')!r}, not {ACTION!r}; {ask}")
    if latest_entry(PROJECT_DIR, kind="decision", step=APPLIED_ACTION_STEP, status="applied",
                    approval=answer.get("id")) is not None:
        raise ValueError(f"{answer.get('id')} was already acted on; {ask} again")
    return answer


def result_recorded(arn, status):
    # True when the run log already has this run's `status` result. A result written
    # before an approved retry belongs to the attempt that failed, not to this one.
    entry = latest_entry(PROJECT_DIR, kind="job", step=RUN_LOG_STEP, arn=arn, status=status)
    if entry is None:
        return False
    retried = latest_entry(PROJECT_DIR, kind="decision", step=APPLIED_ACTION_STEP,
                           status="applied", arn=arn, action="retry")
    return not (retried and retried.get("retried_result") == entry["id"])


def run_endpoint_name(sdk_run_id):
    # The temporary endpoint a hub-model run deploys: po-<sdk run id>, or the SDK run id
    # itself when it already starts with po- (the SDK's deploy_name), at most 63 chars.
    rid = str(sdk_run_id or "run").lower()
    return (rid if rid.startswith("po-") else "po-" + rid)[:63]


def deletes_its_endpoint():
    # True when the run deployed a temporary endpoint (a hub-model target) that stop()
    # deletes: cleanup_after_run=False keeps it.
    return not ENDPOINT_NAME and ":hub-content/" in MODEL_ID and CLEANUP_AFTER_RUN


def endpoint_billing(name):
    # True while the endpoint exists and is not being deleted.
    from botocore.exceptions import ClientError

    try:
        status = boto3.client("sagemaker", region_name=REGION).describe_endpoint(
            EndpointName=name)["EndpointStatus"]
    except ClientError as exc:
        if "Could not find endpoint" in str(exc):
            return False
        raise
    return status != "Deleting"


def kept_endpoint(results):
    # The endpoint a cleanup_after_run=False run deployed and kept, or None.
    target = (results.target if results is not None else None) or {}
    return target.get("endpoint_kept")


def target_fields(results):
    # What the production handoff needs to know about the target: its kind (hub,
    # package, bedrock, endpoint) and, for an endpoint target, its name and component.
    target = (results.target if results is not None else None) or {}
    endpoint = target.get("kind") == "endpoint"
    return {"target_kind": target.get("kind"),
            "target_endpoint": target.get("endpoint_name") if endpoint else None,
            "target_inference_component": target.get("inference_component") if endpoint else None}


def candidate():
    # The contract's candidate kinds this workflow runs, picked from the recorded
    # MODEL_ID. A model package is refused, not sent to from_bedrock_model.
    from sagemaker.train.prompt_optimization import PromptOptimizationCandidate

    refuse_unsupported_target()
    if ENDPOINT_NAME:
        # inference_component only for an endpoint with two or more components: the
        # SDK picks a single one itself and refuses a name for one component or none.
        if INFERENCE_COMPONENT_NAME:
            return PromptOptimizationCandidate.from_endpoint(
                ENDPOINT_NAME, inference_component=INFERENCE_COMPONENT_NAME
            )
        return PromptOptimizationCandidate.from_endpoint(ENDPOINT_NAME)
    if ":hub-content/" in MODEL_ID:
        # hosting_config_name only when set: an older SDK refuses the unknown key.
        extra = {"hosting_config_name": DEPLOY_CONFIG_NAME} if DEPLOY_CONFIG_NAME else {}
        return PromptOptimizationCandidate.from_hub_model(
            MODEL_ID, accept_eula=ACCEPT_EULA,
            instance_type=DEPLOY_INSTANCE_TYPE or None,
            model_execution_role=DEPLOY_ROLE_ARN or None,
            cleanup_after_run=CLEANUP_AFTER_RUN,
            **extra,
        )
    return PromptOptimizationCandidate.from_bedrock_model(MODEL_ID)


def run_tags():
    # po-run-id keys the run log. For an endpoint target the SDK cannot tell which
    # model the endpoint serves, so the template passes it as sagemaker:base-model-id
    # for the leaderboard; the SDK tags hub and Bedrock targets itself. These tags
    # land on the run's SageMaker resources (pipeline, jobs, lineage, a temporary
    # endpoint) only: Bedrock prompts, the APO job and an SDK-deployed grader Lambda
    # carry the execution-role policy's sagemaker:prompt-optimization-* tags instead.
    tags = [{"Key": "po-run-id", "Value": RUN_ID}]
    if ENDPOINT_NAME and BASE_MODEL_ID:
        tags.append({"Key": "sagemaker:base-model-id", "Value": BASE_MODEL_ID})
    return tags


def grader():
    # One APO scoring method. A programmatic objective (one metric or a deterministic
    # composite) is the Lambda the grader step deployed; a judge objective is its rubric.
    from sagemaker.train.prompt_optimization import Grader

    if bool(GRADER_LAMBDA_ARN) == bool(JUDGE_RUBRIC_FILE):
        raise ValueError("set exactly one of GRADER_LAMBDA_ARN (programmatic grader) "
                         "and JUDGE_RUBRIC_FILE (LLM-as-a-judge grader)")
    if GRADER_LAMBDA_ARN:
        return Grader(lambda_arn=GRADER_LAMBDA_ARN, metric_label=GRADER_METRIC)
    if not JUDGE_MODEL_ID:
        raise ValueError("the judge path needs JUDGE_MODEL_ID, an APO-supported judge model")
    return Grader(rubric=judge_rubric(), judge_model=JUDGE_MODEL_ID, metric_label=GRADER_METRIC)


def evaluation():
    # The held-out evaluation the user chose: the optimized prompt only (the
    # default when the parity check passes), both prompts, or none
    # (evaluation=None runs no GenAIEvaluation job).
    from sagemaker.train.prompt_optimization import PromptOptimizationEvalConfig

    if EVALUATION_MODE not in EVALUATION_MODES:
        raise ValueError(f"EVALUATION_MODE must be one of {EVALUATION_MODES}")
    if EVALUATION_MODE == "none":
        return None
    kwargs = {}
    if LEADERBOARD_ARN:
        kwargs["leaderboard_arn"] = LEADERBOARD_ARN  # omitted = the project's leaderboard
    return PromptOptimizationEvalConfig(
        dataset=HELDOUT_VERSION or HELDOUT_S3,
        criteria=EVAL_CRITERIA_ARN,
        compare_with_initial_prompt=EVALUATION_MODE == "both",
        judge_model=EVAL_JUDGE_MODEL_ID or None,
        role=EVAL_ROLE_ARN,
        mlflow_resource_arn=MLFLOW_APP_ARN,
        **kwargs,
    )


# Cell 3: Preflight (ACTION "preflight" only; the launch runs the same checks)
# -----------------------------------------------------------------------------
if ACTION == "preflight":
    preflight_rows = preflight()
    print(f"preflight passed: {len(preflight_rows)} optimization rows, target {MODEL_ID}, "
          + ("no held-out evaluation" if EVALUATION_MODE == "none" else
             "no optimization row in the held-out file"))
    access, access_denied_by, access_notes = record_leaderboard_access()
    print(f"leaderboard write ({LEADERBOARD_ACTION}): {access}"
          + (f", denied by {', '.join(access_denied_by)}" if access_denied_by else "")
          + (f" ({'; '.join(access_notes)})" if access_notes else ""))

# Cell 4: Start the run (only when this RUN_ID has not been launched)
# -----------------------------------------------------------------------------
launch = latest_entry(PROJECT_DIR, kind="job", step=RUN_LOG_STEP, status="launched", run_id=RUN_ID)
if ACTION == "launch_or_check" and launch is None:
    from sagemaker.train.prompt_optimization import PromptOptimizationTask, PromptOptimizer

    refuse_unsupported_target()  # before every other check: a model package never runs
    task_grader = grader()  # raises unless exactly one grader path is set
    validate_launch_approval()

    rows = preflight()  # raises on a train / held-out overlap, before optimize()
    optimizer = PromptOptimizer(
        candidate=candidate(),
        task=PromptOptimizationTask(
            prompt=BASELINE_PROMPT,
            dataset=rows,
            dataset_arn=TRAIN_VERSION or None,  # lineage only; the rows are `rows`
            reference_field=REFERENCE_FIELD,
            grader=task_grader,
        ),
        evaluation=evaluation(),
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
        project_id=PROJECT_ID,
        tags=run_tags(),
        role=PIPELINE_ROLE_ARN,
        sagemaker_session=sagemaker_session(),
    )
    # optimize() starts the execution and returns at once. Never call run.wait()
    # here: it would block the turn for the whole run (APO alone can take over an hour).
    run = optimizer.optimize()
    # run_id is the skill run id (the lookup key); sdk_run_id is the SDK's, informational.
    launch_id = record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                           status="launched", arn=run.arn, run_id=RUN_ID,
                           sdk_run_id=run.run_id, run_prefix=run.run_prefix,
                           objective_decision=OBJECTIVE_DECISION_ID,
                           launch_approval=LAUNCH_APPROVAL_ID,
                           train_s3=TRAIN_S3, train_version=TRAIN_VERSION or None,
                           heldout_s3=HELDOUT_S3 or None,
                           heldout_version=HELDOUT_VERSION or None,
                           inference_params={key: value for key, value in (
                               ("max_tokens", MAX_TOKENS), ("temperature", TEMPERATURE))
                               if value is not None})
    print(f"started {run.arn} ({run.run_id}) for {MODEL_ID}; run-log entry {launch_id}")
    launch = latest_entry(PROJECT_DIR, kind="job", step=RUN_LOG_STEP, status="launched", run_id=RUN_ID)

# Cell 5: Stop, retry or release (ACTION "stop" / "retry" / "release" only)
# -----------------------------------------------------------------------------
if ACTION in RUN_ACTIONS:
    from sagemaker.train.prompt_optimization import PromptOptimizationRun

    if launch is None:
        raise ValueError(f"run {RUN_ID} was never launched; there is nothing to {ACTION}")
    acted_run = PromptOptimizationRun.from_arn(launch["arn"], sagemaker_session=sagemaker_session())
    # raises unless the user approved this ACTION (for a release, the approval that fits
    # the run's status)
    answer = require_action_approval(acted_run.status)
    # The failed result a retry supersedes, so the retried attempt's result is recorded afresh.
    previous = (latest_entry(PROJECT_DIR, kind="job", step=RUN_LOG_STEP, arn=launch["arn"],
                             status="failed") if ACTION == "retry" else None)
    done, live_endpoint = True, None
    if ACTION == "stop":
        # Stops the execution, its eval jobs and its APO job (waiting up to 15 minutes for
        # them), then deletes the run's temporary endpoint unless it was kept
        # (cleanup_after_run=False). When that wait times out, stop() returns WITHOUT
        # deleting anything, so the stop is done only once the run is terminal and the
        # endpoint it deletes is gone; until then the approval stays unused.
        acted_run.stop()
        done = acted_run.status in PIPELINE_TO_RUN_LOG_STATUS
        if done and deletes_its_endpoint():
            name = run_endpoint_name(acted_run.run_id or launch.get("sdk_run_id"))
            if endpoint_billing(name):
                done, live_endpoint = False, name
    elif ACTION == "retry":
        acted_run.retry()  # re-runs the failed step and its dependents; reuses the endpoint
    else:
        acted_run.release()  # deletes what the run deployed; cannot be undone
    if done:
        applied_id = write_entry(PROJECT_DIR, kind="decision", step=APPLIED_ACTION_STEP,
                                 iteration=RUN_LOG_ITERATION, status="applied", arn=launch["arn"],
                                 run_id=RUN_ID, action=ACTION, approval=answer.get("id"),
                                 retried_result=previous["id"] if previous else None)
        print(f"{ACTION} done for {launch['arn']} ({RUN_ID}); run-log entry {applied_id}")
    elif live_endpoint:
        print(f"{launch['arn']} is {acted_run.status}, but its temporary endpoint {live_endpoint} "
              "still exists and keeps billing per instance-hour: stop() waited 15 minutes for "
              "the run's jobs to end and deleted nothing. The stop approval is not used up. "
              "Run this script again with the same ACTION on a later turn to finish the stop.")
    else:
        print(f"{launch['arn']} is still {acted_run.status} after stop(); nothing was deleted, "
              "and any temporary endpoint it deployed keeps billing. The stop approval is not used up. Run "
              "this script again with the same ACTION on a later turn to finish the stop.")

# Cell 6: Check the run - the result once it ends
# -----------------------------------------------------------------------------
if ACTION != "preflight":
    from sagemaker.train.prompt_optimization import PromptOptimizationRun

    execution_arn = launch["arn"]
    run = PromptOptimizationRun.from_arn(execution_arn, sagemaker_session=sagemaker_session())
    pipeline_status = run.status
    for name, step in run.describe()["steps"].items():
        print(f"  {name:<19} {step.get('status') or '':<11} {step.get('failure_reason') or ''}")
    terminal = pipeline_status in PIPELINE_TO_RUN_LOG_STATUS

    if not terminal:
        print(f"{execution_arn} is {pipeline_status} (now: {run.current_step}); "
              "run this script again later")
    elif not result_recorded(execution_arn, PIPELINE_TO_RUN_LOG_STATUS[pipeline_status]):
        status = PIPELINE_TO_RUN_LOG_STATUS[pipeline_status]
        results = run.results if pipeline_status == "Succeeded" else None
        endpoint_kept = kept_endpoint(results)
        failed = {n: s.get("failure_reason") for n, s in run.describe()["steps"].items()
                  if s.get("status") == "Failed"}
        record_job(PROJECT_DIR, step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION, status=status,
                   arn=execution_arn, run_id=RUN_ID, sdk_run_id=run.run_id,
                   pipeline_status=pipeline_status,
                   apo_job_arn=results.apo_job_arn if results else None,
                   failure_message=json.dumps(failed) if failed else None,
                   heldout_score=heldout_scores(results.scores) if results else None,
                   winner=results.winner_key if results else None,
                   kept_endpoint=endpoint_kept)
        if results is not None and results.optimized_prompt.prompt_version_arn:
            # The optimized prompt with both scores, naming the launch entry rather than
            # copying it.
            write_entry(PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
                        status="published", job_entry=launch["id"], apo_job_arn=results.apo_job_arn,
                        optimized_prompt_uri=results.optimized_prompt.prompt_version_arn,
                        initial_prompt_uri=results.initial_prompt_version_arn,
                        initial_prompt=BASELINE_PROMPT,
                        optimized_prompt=results.optimized_prompt.text,
                        train_score=train_scores(results),
                        heldout_score=heldout_scores(results.scores), winner=results.winner_key,
                        kept_endpoint=endpoint_kept, **target_fields(results))
        print(json.dumps({"pipeline_status": pipeline_status,
                          "train_score": train_scores(results) if results else None,
                          "heldout_score": heldout_scores(results.scores) if results else None,
                          "winner": results.winner_key if results else None,
                          "initial_prompt": BASELINE_PROMPT if results else None,
                          "optimized_prompt": results.optimized_prompt.text if results else None,
                          "kept_endpoint": endpoint_kept,
                          "failed_steps": failed or None}, indent=2, default=str))
        if endpoint_kept:
            print(f"The run kept its endpoint {endpoint_kept} (cleanup_after_run=False); it "
                  "bills per instance-hour until the user deletes it. Show it at Checkpoint 5.")
        if pipeline_status == "Failed":
            print("A failed run keeps what it deployed. A temporary endpoint (hub-model targets "
                  "only) keeps billing per instance-hour until it is deleted as overview.md "
                  "Checkpoint 2 states; deletion cannot be undone. After the user approves, "
                  "run.retry() re-runs the failed step and its dependents and reuses the endpoint; run.release() deletes "
                  "it instead. Ask the failed-run checkpoint (overview.md, Checkpoint 6).")
        if pipeline_status == "Stopped" and not ENDPOINT_NAME and ":hub-content/" in MODEL_ID:
            print(f"A stopped run cannot be retried. If its temporary endpoint "
                  f"{run_endpoint_name(run.run_id or launch.get('sdk_run_id'))} still exists, "
                  "it keeps billing until run.release() deletes it: ask the stopped-run form "
                  "of the failed-run checkpoint (overview.md, Checkpoint 6).")
    else:
        print(f"{execution_arn} ended {pipeline_status}; its result is already in the run log")
