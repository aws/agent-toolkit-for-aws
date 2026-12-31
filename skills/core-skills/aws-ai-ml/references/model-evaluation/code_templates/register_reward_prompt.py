# Cell 0 [markdown]: Register a Custom Judge Metric as a RewardPrompt Evaluator
#
# Registers one judge prompt as a SageMaker Hub RewardPrompt evaluator
# (AWS/Evaluator v2.1.0) that declares the one metric the judge returns, a number or a
# class. Run this before authoring the EvaluationCriteria document that references the
# resulting evaluator ARN.

# Cell 1: Dependencies — use the verified sdk-getting-started environment and do not
# install or upgrade packages here. Its SageMaker Python SDK (sagemaker_train) provides
# Evaluator.create with output_metrics and judge_models. If Evaluator.create raises
# "unexpected keyword argument 'output_metrics'", the environment holds an older SDK:
# rerun the sdk-getting-started setup to install a release that has it.

# Cell 2: Configuration
# Set AWS region before importing the SageMaker SDK — Evaluator.create is a
# regional SageMaker Hub call, and the evaluation job reads the prompt in its own
# region, so the evaluator registers in the region of the evaluation job and its criteria.
import os

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

EVALUATOR_NAME = "[EVALUATOR_NAME]"
# The prompt file written from the metric plan, or an s3:// URI of it in REGION.
PROMPT_SOURCE = "[PROMPT_SOURCE]"
JUDGE_MODEL_ID = "[JUDGE_MODEL_ID]"
# The one metric the judge returns, named exactly as the metric plan names it, Type
# "number" for a score or "categorical" for a class.
# e.g. [{"Name": "tone", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": False}]
OUTPUT_METRICS = [OUTPUT_METRICS]

if len(OUTPUT_METRICS) != 1 or OUTPUT_METRICS[0].get("Type") not in ("number", "categorical"):
    raise ValueError("OUTPUT_METRICS must hold exactly one metric of Type 'number' or 'categorical'")

# Cell 3: Register the evaluator
from sagemaker.ai_registry.evaluator import Evaluator
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

evaluator = Evaluator.create(
    name=EVALUATOR_NAME,
    type="RewardPrompt",
    source=PROMPT_SOURCE,
    judge_models=[{"InferenceProvider": "Bedrock", "ModelId": JUDGE_MODEL_ID}],
    output_metrics=OUTPUT_METRICS,
)
print("Reward Prompt ARN: %s" % evaluator.arn)
