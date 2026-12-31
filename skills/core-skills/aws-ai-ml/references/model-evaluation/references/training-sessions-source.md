# Training Sessions Source Validation

Required before evaluating a model that came from a SageMaker Training Session. LLM-as-Judge (`llmaaj-evaluation.md`) and Custom Scorer (`custom-scorer-evaluation.md`) both run these checks.

1. Read the source run manifest and its final `checkpoints.jsonl` record. Require manifest status `Succeeded` or `SucceededCleanupUnverified` (training finished; only teardown is unconfirmed, so also tell the user to check the session is stopped), `final: true`, and a non-empty `sampler_path`.
2. Require the requested ARN to equal that final `sampler_path`. Reject `state_path`, a rolling/non-final checkpoint, or a different package-group version; do not silently select the latest package.
3. Run `aws sagemaker describe-model-package --model-package-name <sampler_path>` and require `ModelPackageStatus` to be `Completed`.
4. Verify the package exposes the model lineage and inference/evaluation metadata required by this evaluation workflow. If compatibility cannot be established, tell the user there is no validated evaluation workflow for this package and stop before generating or submitting evaluation code.
5. Preserve the source session name, run directory, final checkpoint step, and `sampler_path` in the evaluation configuration and output lineage.
