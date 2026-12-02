# Hosting Fallback for a Service-Hosted Evaluation Candidate

Use this workflow only after a GenAIEvaluation job whose candidate the service hosts through an AI recommendation job (a JumpStart base model or a fine-tuned model package) reached terminal `Failed` because that AI recommendation job failed. The evaluation template submits only an open JumpStart base model; a gated one comes from a job created without it.

## Resume This Recovery

A recovery is identified by its `incident` / `recorded` entry, whose `symptom` is
`service_hosting_failure` or `service_hosting_capacity`. Read decisions whose `incident_id` field is that incident id and job launch entries whose
`hosting_incident_id` or `capacity_incident_id` field is that id. Resume from the newest state:

- `direct-endpoint`: finish deployment configuration and approval in Step 3, then record `endpoint-planned` before creating anything.
- `endpoint-planned`: describe the recorded endpoint name. If it is `Creating`, `Updating`, `SystemUpdating`, or `RollingBack`, wait. If it is `InService`, record `endpoint-ready`. If it is `Failed`, `OutOfService`, or `UpdateRollbackFailed`, record `endpoint-failed` and follow Step 3's failure branch. If it is `Deleting`, wait until it is gone, record `endpoint-failed`, and do not recreate it without another recovery choice. If the endpoint does not exist and no `endpoint-failed` decision follows this plan, read the recorded model and endpoint-configuration names: reuse them only when their live definitions equal the approved configuration; when either differs, report it and offer its permanent cleanup before rebuilding. Then create the recorded endpoint name once. Do not choose another name unless the user approves a retry through Step 3's capacity branch.
- `endpoint-failed`: follow Step 3's failure branch without retrying automatically.
- `endpoint-ready`: Step 4, unless a matching job launch entry already exists; then collect that job and never submit another.
- `replacement-launched`: collect that job.
- `replacement-completed`, `replacement-failed`, `replacement-stopped`, `verification-failed`, or `launch-declined`: offer the recorded endpoint's cleanup.
- `wait`, `quota-help`, `endpoint-deleted`, or `endpoint-kept`: the recovery is closed; do not enter it again.

If a matching replacement launch entry exists without a `replacement-launched` decision, the submission succeeded before state recording. Write the missing decision from that launch entry and collect it; never resubmit.

## Step 1: Confirm This Failure Qualifies

Read the job with `aws sagemaker describe-job --job-name <name> --job-category GenAIEvaluation --region <region>`. Enter this workflow only when all of these hold:

- `JobStatus` is `Failed`.
- `JobConfigDocument.EvaluationCandidate.Models` has one model with `InferenceProvider` `SAGEMAKER` and no `EndpointArn`, in a form the service hosts: a versioned hub-content Model ARN in `ModelIdentity.ModelId` alone (a JumpStart base model), or an `InputModelPackageArn` with its base model in `ModelId` (a fine-tuned model package).
- `FailureReason` names the failed AI recommendation job: it contains `The AI recommendation job "<recommendation-job-name>" failed:`, as a `ClientError:` or a `PlatformError:`.

The text after `failed:` is the recommendation job's own reason, and `FailureReason` is the only copy of it: the service deletes a failed recommendation job, so `aws sagemaker describe-ai-recommendation-job` returns `ResourceNotFound` for it. Take the recommendation job name only from the quoted name in `FailureReason`, and require it to match `^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}$`. From the reason, keep only the literal `ml.*` instance types it names as failed, as in `Endpoint provision failed (instance: ml.p5.48xlarge)`. Do not infer another failed type. A `CreateJob` rejection, a Bedrock or endpoint candidate, and a failure whose `FailureReason` names no failed AI recommendation job do not enter this workflow; report them normally.

Record the qualifying failure with the shared run-log writer as `incident` / `recorded`, using the failed launch entry's `step` and `iteration`. Set `stage` to that step, `symptom` to `service_hosting_failure`, `evidence` to the complete customer `FailureReason`, `arn` to the failed evaluation ARN, and `cause` to null; also record the candidate (the versioned Hub model ARN, or the model package ARN and its base model), the recommendation job name and the explicitly failed instance types. Keep the printed incident entry id. On resume, read the newest matching incident and entries whose `incident_id` field is that id before repeating any step.

## Step 2: Choose the Recovery

Show the recommendation job's reason, with any fix it states, such as a chat template the model lacks or the S3 permissions the execution role needs. Ask the user to choose between retrying the same evaluation later, after any fix the reason names; requesting quota or capacity help when the reason names a quota or capacity (a quota as § When an Evaluation Fails for Quota of `evaluation-quota.md` says); and deploying the same model directly to a SageMaker real-time endpoint before retrying. A quota increase does not guarantee physical capacity.

Present and recommend direct deployment when the candidate has a hosting configuration on an instance type not established as failed that the endpoint-usage quota rule keeps selectable: for a JumpStart base model, a supported type of the exact Hub version whose hosting configuration publishes an example request with a `messages` body; for a fine-tuned model package, a published configuration of `../../model-deployment/references/deploy-oss-sagemaker.md` Step 2. Otherwise recommend retrying later. When the candidate has no such configuration, do not offer direct deployment and say why; a model whose tokenizer has no chat template, for one, fails the same way on an endpoint, because the evaluation sends chat requests.

For direct deployment, disclose that the endpoint bills per instance-hour until deleted, the service-hosted job and direct endpoint use different serving configurations, and the leaderboard records the endpoint ARN as a separate candidate from the Hub model or model package ARN. A gated model also needs the user's acceptance of its EULA, which deployment asks for. This choice enters deployment configuration; the normal deployment summary presents the exact instance, hourly cost and cleanup before the user approves provisioning.

⏸ Wait for the user's recovery choice. Record it with the incident's `step` and `iteration` as a `decision` whose status is `direct-endpoint`, `wait`, or `quota-help`, and pass the incident id as `--field incident_id=<incident-id>`.

## Step 3: Deploy Directly

For `direct-endpoint`, keep the same candidate and hand it off as an `evaluation-hosting-fallback` carrying the explicitly failed types:

- **JumpStart base model:** extract the content name and version from the Hub model ARN, and return to `../../model-selection/references/select-for-deployment.md` Step 5A with the handoff and that version. The handoff reads that exact Hub version, selects an untried supported configuration, and does not offer another AI Recommendation Job.
- **Fine-tuned model package:** enter `../../model-deployment/overview.md` Step 1 from the model package ARN with the handoff. It deploys a `new` single-model real-time endpoint, never a Multi-Adapter Endpoint, because the evaluation invokes an endpoint candidate without an inference component name.

Continue through `../../model-deployment/overview.md` as an `evaluation-hosting-fallback`. It deploys a same-account, same-region, single-model real-time endpoint directly. After the deployment summary is approved and before `CreateEndpoint`, use the incident's `step` and `iteration` to write an `endpoint-planned` decision with the approved endpoint, model and endpoint-configuration names, the exact model version or model package ARN, hosting configuration, primary and fallback instance types, and the incident id as its `incident_id` field. A resumed `endpoint-planned` state describes those exact resources before deciding whether creation is still needed.

Once the endpoint reaches `InService`, write an `endpoint-ready` decision with its ARN and the incident id as its `incident_id` field. Return here at Step 4 instead of ending deployment or offering monitoring.

If direct deployment fails, immediately write an `endpoint-failed` decision with the AWS error, endpoint name, any created model and endpoint-configuration names, and the incident id as its `incident_id` field. For a reservation, follow `../../model-deployment/references/reserved-capacity.md` Step 4. For on-demand `InsufficientInstanceCapacity`, follow `../../model-deployment/references/capacity-error.md`. A retry the user chooses there must use a new endpoint name and write a newer `endpoint-planned` decision with the replacement names and approved configuration before `CreateEndpoint`; the newest plan is authoritative on resume. If `CreateEndpoint` raises an endpoint-instance `ResourceLimitExceeded`, report the named quota and return to Step 2's wait or quota-help choices; do not retry automatically. A fine-tuned package whose training wrote no merged weights cannot be a single-model endpoint: report it and return to Step 2's wait or quota-help choices. Do not offer another model or Region. When the user chooses retry later, or no same-region option succeeds, write a `wait` decision with the incident id as its `incident_id` field before stopping; `quota-help` records the corresponding choice. Offer permanent cleanup of the failed deployment's non-billing model and endpoint configuration.

## Step 4: Verify and Retry the Evaluation

After the endpoint reaches `InService`, follow `../overview.md` § Choosing the candidate for every `EndpointArn` candidate, including its compatibility check. Verify that the evaluation role has the existing-endpoint permissions listed there. If verification fails, report it, write a `verification-failed` decision with the endpoint ARN and the incident id as its `incident_id` field, and offer endpoint cleanup.

Build a fresh evaluation from the failed job and its recorded launch entry. Preserve `ROLE_ARN`, `ACCEPT_EULA`, criteria, judge, dataset and optional DataSet ARN, sample count, inference parameters, MLflow app and experiment, leaderboard, project, prompt-template, retrieval settings, `RUN_LOG_STEP`, `RUN_LOG_ITERATION` and `RUN_LOG_FIELDS`. Change only the candidate identity to `INFERENCE_PROVIDER="SAGEMAKER"` and the new `[ENDPOINT_ARN]`, with `[MODEL_ID]` and `[INPUT_MODEL_PACKAGE_ARN]` empty, and `[CUSTOMIZATION_TECHNIQUE]` as `../overview.md` sets it for a deployed endpoint. Take `[JOB_NAME]` from the failed script; when only the submitted name remains, remove its final `-<epoch>-<6 hex>` suffix. Take the original configured output base from the failed script; when only the job-scoped `S3OutputPath` remains, remove its final segment only when that segment equals the submitted job name. Stop rather than guessing either value.

Add `hosting_incident_id`, `hosting_failed_job_arn` and `hosting_endpoint_arn` to `[RUN_LOG_FIELDS]`. Show the normal evaluation launch summary and obtain its approval before submitting the replacement job.

⏸ Wait for the user's approval. If the user declines, write a `launch-declined` decision with the incident id as its `incident_id` field, then offer endpoint cleanup.

After submission, write a `replacement-launched` decision with the replacement job ARN, endpoint ARN, the incident's `step` and `iteration`, and the incident id as its `incident_id` field. The replacement is an endpoint candidate, so any failure is reported normally and never re-enters eligibility. If the session resumes before this decision is written, *Resume This Recovery* finds the launch entry by its incident id and collects rather than resubmitting.

When collection finds the replacement terminal, write a decision with the incident id as its `incident_id` field: `replacement-completed`, `replacement-failed`, or `replacement-stopped`, with the replacement job ARN and endpoint ARN. Then offer permanent endpoint cleanup through `../../model-deployment/overview.md`. After the user chooses, write `endpoint-deleted` or `endpoint-kept` as the closing decision. Never delete the endpoint without approval.
