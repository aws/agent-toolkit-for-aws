# scripts/mlflow_reference.py
# Reference for reading the MLflow metrics of a training job as data.
# The agent reads this to understand the pattern, then writes
# its own code adapted to the user's task. Run it with the
# Python of the sdk-getting-started environment.

import os

os.environ["AWS_DEFAULT_REGION"] = "[REGION]"

from sagemaker.core import Attribution, set_attribution
from sagemaker.train import get_metric_history

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# Every metric the run logged, keyed by its own name, each a list of
# MetricPoint(step, value, timestamp) sorted by step. The call connects
# to the job's MLflow app and run itself.
history = get_metric_history("[TRAINING_JOB_NAME]")
print(sorted(history))

# "loss" and "val_loss" resolve to the recipe's names (total_loss or
# train/loss, val_eval_total_loss or val/loss). An unknown name raises
# ValueError and lists the metrics the run has.
for point in get_metric_history("[TRAINING_JOB_NAME]", metrics=["loss"])["loss"]:
    print(f"step={point.step}, value={point.value:.4f}")
