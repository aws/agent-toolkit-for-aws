# Cell 0 [markdown]: Register a Custom Scorer Reward Function
#
# Registers an already-deployed scorer Lambda, by its Lambda ARN, as a SageMaker
# Hub RewardFunction evaluator (AWS/Evaluator v2.1.0) that declares the metrics
# it emits. Run this before authoring the EvaluationCriteria document that
# references the resulting evaluator ARN.

# Cell 1: Dependencies — use the verified sdk-getting-started environment and do not
# install or upgrade packages here. Its SageMaker Python SDK (sagemaker_train) provides
# Evaluator.create with output_metrics and judge_models. If Evaluator.create raises
# "unexpected keyword argument 'output_metrics'", the environment holds an older SDK:
# rerun the sdk-getting-started setup to install a release that has it.

# Cell 2: Configuration

# Set AWS region before importing the SageMaker SDK — Evaluator.create is a
# regional SageMaker Hub call, so the reward function must register in the same
# region as the evaluation job and its criteria.
import os
import re

REGION = "[REGION]"
os.environ["AWS_DEFAULT_REGION"] = REGION

LAMBDA_ARN = "[LAMBDA_ARN]"
EVALUATOR_NAME = "[EVALUATOR_NAME]"

# One entry per metric the Lambda emits, named exactly as the metric plan names it.
# e.g. [{"Name": "accuracy", "Type": "number", "Direction": "higher_is_better", "RequiresGroundTruth": True}]
OUTPUT_METRICS = [OUTPUT_METRICS]

# Only a deployed Lambda ARN is accepted. Given a local file path instead,
# Evaluator.create would deploy a new Lambda itself.
if not re.match(r"^arn:aws[a-z\-]*:lambda:", LAMBDA_ARN):
    raise ValueError("LAMBDA_ARN must be a deployed Lambda function ARN (arn:<partition>:lambda:...), got: %s" % LAMBDA_ARN)

# Cell 3: Register the evaluator

from sagemaker.ai_registry.evaluator import Evaluator
from sagemaker.core import Attribution, set_attribution

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

evaluator = Evaluator.create(
    name=EVALUATOR_NAME,
    type="RewardFunction",
    source=LAMBDA_ARN,
    output_metrics=OUTPUT_METRICS,
)
print("Reward Function ARN: %s" % evaluator.arn)
