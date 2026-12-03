# Deploy Base Model Plan

Keep `PLAN.md` current: you MUST re-read it at the start of EVERY step, then record each step's status (⬜ not started, 🔄 in progress, ✅ completed) and, under the step, the `id` of every `run-log.jsonl` entry it produced. Mark a step ✅ the moment it is done, before you read anything for the next step.

**Recommended for:** Users who want to deploy a catalog model without fine-tuning. They may have selected the model already or may need model selection.

## Guidance

- Whether the user named a model or needs one selected, offer evaluation on their use case before deployment. Explain that evaluation provides evidence about quality, latency, and expected cost, and that it launches a billed evaluation job per candidate. Evaluation is a recommendation, not a gate; if the user declines, omit the optional evaluation steps. Only a decline removes them: a plan step the host offers for moving on, or a message such as "skip to model selection", keeps them.

## Plan

1. **Define Use Case**: Capture or reuse the business problem, quality goal, users, and deployment constraints. _(Capability: use-case-specification)_
2. **Resolve or Select Base Model**: Resolve a named model, or shortlist candidates across SageMaker and Amazon Bedrock that fit the use case and deployment constraints, then confirm the models to evaluate (every model starts selected), or, when the user declined evaluation, pick one model to deploy. _(Capability: model-selection)_
3. **Evaluate Dataset**: Validate representative examples for evaluation. _(Capability: dataset-quality)_ _(Optional: include when the user accepts evaluation.)_
4. **Transform Dataset**: Convert the examples to the evaluation format when needed. _(Capability: dataset-transformation)_ _(Optional: include when the user accepts evaluation.)_
5. **Evaluate Candidate**: Measure use-case quality, latency, and cost against the user's requirements. A selected model is a shortlist of one. _(Capability: model-evaluation)_ _(Optional: include when the user accepts evaluation.)_
6. **Review Evaluation**: Show the leaderboard and ask the user which evaluated model to deploy, and on which route for a model offered both ways. Recommend deployment when a candidate meets the bar. If none does, explain the gap and recommend improving it or comparing another candidate. The user may still choose deployment. _(Optional: include when evaluation runs.)_
7. **Deploy Model**: Make the chosen model callable: create and test an endpoint for a SageMaker model, or provide the Converse API call for a model Amazon Bedrock already hosts. _(Capability: model-deployment)_
