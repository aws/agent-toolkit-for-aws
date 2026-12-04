# Synthetic Dataset Generation Template

# Cell 0 [markdown]: Synthetic Dataset Generation

# Cell 1: Verify the SDK

# %pip install --upgrade 'sagemaker>=3.30.0,<4.0' boto3 -q  # NOTEBOOK_ONLY
# This cell confirms imports resolve before we submit jobs.
from sagemaker.ai_registry import DataPreparer, DatasetJobConfig, JobCategory
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

print("DataPreparer ready:", DataPreparer)

# Cell 2: Discover Available Fields

# Print the full schema tree — shows every field, type, required flag,
# and description for synthetic dataset generation jobs. New fields added by the service appear
# here automatically with no SDK update needed.
DatasetJobConfig.print_schema(JobCategory.SYNTHETIC_DATA_GENERATION)

# Cell 3: Configure Intelligent Defaults

from sagemaker.core.helper.session_helper import Session

session = Session()
ROLE_ARN = "[ROLE_ARN]"
bucket = session.default_bucket()
OUTPUT_S3_URI = f"s3://{bucket}/output/"

print(f"✅ Role:   {ROLE_ARN}")
print(f"✅ Bucket: {bucket}")
print(f"✅ Output: {OUTPUT_S3_URI}")

# Cell 4: Job Configuration

JOB_BASE_NAME = ""      # e.g., "sdg-my-project" — SDK appends "-{UTC-timestamp}"
DATASET_NAME = ""       # name for the resulting DataSet
SPEC_S3_URI = ""        # e.g., "s3://my-bucket/input/my-spec/task_description.txt"
INPUT_DATA_S3_URI = ""  # optional — CDG contextual data
NUM_SAMPLES = 100       # 1..50000, full-run size
IS_TABULAR = False      # set True if Step 1b confirmed tabular generation
SAMPLE_SIZE = 5 if IS_TABULAR else 10  # sample run size (smaller for tabular — CSV structure verification needs fewer rows)
GENERATION_MODEL = "us.anthropic.claude-haiku-5-5"     # model for data generation
VERIFICATION_MODEL = "us.anthropic.claude-sonnet-5"    # model for sample verification
CODE_GENERATION_MODEL = "us.anthropic.claude-sonnet-5" # model for code generation (spec-based sample run)

# MLflow tracking — default-on. Replace the placeholders below with the values
# resolved in Step 1e (Resolve MLflow App) above. All three keys are
# mandatory. Set to None only if the user explicitly opted out. The check
# that follows refuses to submit a job if any value is left as its placeholder.
MLFLOW_CONFIG = {
    "MlflowResourceArn":    "[RESOLVED_MLFLOW_ARN]",
    "MlflowExperimentName": "[RESOLVED_MLFLOW_EXPERIMENT_NAME]",
    "MlflowRunName":        "[RESOLVED_MLFLOW_RUN_NAME]",
}  # or None if user opted out
if MLFLOW_CONFIG and any(str(v).startswith("[") for v in MLFLOW_CONFIG.values()):
    raise ValueError(
        "MLFLOW_CONFIG has unresolved placeholder values. Replace each "
        "[RESOLVED_*] entry with your MLflow app ARN, experiment name, "
        "and run name — or set MLFLOW_CONFIG = None to disable MLflow "
        "tracking for this job."
    )

# Project auto-tagging — cross-skill contract. If a SageMaker Project is
# active in conversation context, set PROJECT_ID to the active ProjectId so the
# synthetic dataset generation job carries the sagemaker:project-id tag. Its
# outputs inherit the project from the job and need no tag of their own. Leave
# as None if no active project. See ../projects/references/resource-association.md.
PROJECT_ID = None

# Extra resource tags, {"Key": ..., "Value": ...}: the user's own and any your
# instructions require. Don't repeat a key already set.
TAGS = []  # e.g. [{"Key": "team", "Value": "ml-research"}]
TAGS = TAGS or []  # guard against TAGS being set to None instead of []
if PROJECT_ID:
    TAGS.append({"Key": "sagemaker:project-id", "Value": PROJECT_ID})

# OUTPUT_S3_URI comes from Cell 3; it is passed to each DatasetJobConfig below.
preparer = DataPreparer(base_job_name=JOB_BASE_NAME, sagemaker_session=session, role=ROLE_ARN)

# Cell 5: Sample Generation

WAIT = True

# Build the per-category payload. `DatasetJobConfig` is dynamically validated
# at submit time against the Hub-published JobConfigSchema for
# SyntheticDataGeneration — you can inspect the schema with
#   DatasetJobConfig.print_schema(JobCategory.SYNTHETIC_DATA_GENERATION)

sample_config = DatasetJobConfig(
    dataset_name=f"{DATASET_NAME}-sample",
    generation_config={
        "DatasetSpecification": {"SpecS3Uri": SPEC_S3_URI},
        "NumSamples": SAMPLE_SIZE,
        "ModelConfig": {
            "SampleGenerationModelConfig": {"ModelId": GENERATION_MODEL},
            "SampleVerificationModelConfigs": [{"ModelId": VERIFICATION_MODEL}],
            "CodeGenerationModelConfig": {"ModelId": CODE_GENERATION_MODEL},
        },
    },
    output_data_config={"S3OutputPath": OUTPUT_S3_URI},
)
# Only include InputDataS3Uri when actually provided.
if INPUT_DATA_S3_URI:
    sample_config.generation_config["InputDataS3Uri"] = INPUT_DATA_S3_URI

# Log to SageMaker managed MLflow only when configured in Cell 4.
if MLFLOW_CONFIG:
    sample_config.mlflow_config = MLFLOW_CONFIG

print(f"Submitting sample ({SAMPLE_SIZE} records)…")
if WAIT:
    sample_dataset = preparer.generate(
        sample_config,
        tags=TAGS or None,
    )

    # sample_dataset.arn is the Hub content ARN — pass this downstream to dataset
    # quality evaluation (via DataPreparer.evaluate) or InputData(data_source=
    # sample_dataset.source) for ModelTrainer.
    print()
    print("Sample DataSet.arn    :", sample_dataset.arn)
    print("Sample DataSet.source :", sample_dataset.source)
    print("Sample DataSet.job_arn:", sample_dataset.job_arn)
else:
    sample_job = preparer.generate(
        sample_config,
        wait=False,
        tags=TAGS or None,
    )
    print()
    print(f"Submitted (wait=False). Job ARN: {sample_job.job_arn}")
    print("Re-attach later with DataPreparer.attach(job_arn) to retrieve the DataSet.")

# sample_dataset is used by Cell 6 (refinement) and Cell 7 (full generation)
# to derive the code artifacts path.
# sample_dataset.job_arn is printed last so script-delivery mode can re-attach
# from the next script via DataPreparer.attach("<sample job ARN>").

# Cell 6: Refinement

WAIT = True

# Iteration cell — re-run after generation.py / verifiers.py are updated.
# Skip this cell if you're happy with the initial samples.

RUN_REFINEMENT = False  # ← Set to True after updating code artifacts

if not RUN_REFINEMENT:
    print("⚠️ Refinement is disabled. Set RUN_REFINEMENT = True above after updating your code artifacts.")
else:
    # Derive code artifacts path from the INITIAL SAMPLE (only it has generation_code/)
    code_artifacts_uri = sample_dataset.source[:-len("output/")] + "generation_code/"

    refined_config = DatasetJobConfig(
        dataset_name=f"{DATASET_NAME}-refined",
        generation_config={
            "DatasetSpecification": {
                "CodeArtifacts": {
                    "GenerationCodeS3Uri": code_artifacts_uri + "generation.py",
                    "VerifiersCodeS3Uri":  code_artifacts_uri + "verifiers.py",
                },
            },
            "NumSamples": SAMPLE_SIZE,
            "ModelConfig": {
                "SampleGenerationModelConfig": {"ModelId": GENERATION_MODEL},
                "SampleVerificationModelConfigs": [{"ModelId": VERIFICATION_MODEL}],
            },
        },
        output_data_config={"S3OutputPath": OUTPUT_S3_URI},
    )
    if INPUT_DATA_S3_URI:
        refined_config.generation_config["InputDataS3Uri"] = INPUT_DATA_S3_URI
    if MLFLOW_CONFIG:
        refined_config.mlflow_config = MLFLOW_CONFIG

    print(f"Re-generating {SAMPLE_SIZE} samples with updated code…")
    print(f"  Code artifacts: {code_artifacts_uri}")
    if WAIT:
        refined_dataset = preparer.generate(
            refined_config,
            tags=TAGS or None,
        )
        print()
        print("Refined DataSet.arn   :", refined_dataset.arn)
        print("Refined DataSet.source:", refined_dataset.source)
    else:
        refined_job = preparer.generate(
            refined_config,
            wait=False,
            tags=TAGS or None,
        )
        print()
        print(f"Submitted (wait=False). Job ARN: {refined_job.job_arn}")
        print("Re-attach later with DataPreparer.attach(job_arn) to retrieve the DataSet.")

# Cell 7: Full Generation

WAIT = True

# Reuse the code artifacts from the INITIAL SAMPLE for full-scale generation.
code_artifacts_uri = sample_dataset.source[:-len("output/")] + "generation_code/"

full_config = DatasetJobConfig(
    dataset_name=DATASET_NAME,
    generation_config={
        "DatasetSpecification": {
            "CodeArtifacts": {
                "GenerationCodeS3Uri": code_artifacts_uri + "generation.py",
                "VerifiersCodeS3Uri":  code_artifacts_uri + "verifiers.py",
            },
        },
        "NumSamples": NUM_SAMPLES,
        "ModelConfig": {
            "SampleGenerationModelConfig": {"ModelId": GENERATION_MODEL},
            "SampleVerificationModelConfigs": [{"ModelId": VERIFICATION_MODEL}],
        },
    },
    output_data_config={"S3OutputPath": OUTPUT_S3_URI},
)
if INPUT_DATA_S3_URI:
    full_config.generation_config["InputDataS3Uri"] = INPUT_DATA_S3_URI
if MLFLOW_CONFIG:
    full_config.mlflow_config = MLFLOW_CONFIG

print(f"Submitting full generation ({NUM_SAMPLES} records)…")
if WAIT:
    full_dataset = preparer.generate(
        full_config,
        tags=TAGS or None,
    )
    print()
    print("Full DataSet.arn   :", full_dataset.arn)
    print("Full DataSet.source:", full_dataset.source)
else:
    full_job = preparer.generate(
        full_config,
        wait=False,
        tags=TAGS or None,
    )
    print()
    print(f"Submitted (wait=False). Job ARN: {full_job.job_arn}")
    print("Re-attach later with DataPreparer.attach(job_arn) to retrieve the DataSet.")
