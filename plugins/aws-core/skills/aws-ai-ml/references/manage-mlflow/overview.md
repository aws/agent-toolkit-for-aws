# Manage MLflow

Manages the full lifecycle of SageMaker Managed MLflow apps: discover existing apps, create new ones, update configuration, and safely delete.

## Principles

1. **Resolve before asking.** Resolve region, account ID, and existing apps via AWS CLI or SDK before asking the user for them.
2. **Don't create what the user can provide.** For IAM roles and S3 buckets, list existing ones or ask the user to provide — do not create them. Link to [IAM prerequisites documentation](https://docs.aws.amazon.com/sagemaker/latest/dg/mlflow-app-setup-prerequisites-iam.html) if the user needs to set them up.
3. **Don't hardcode API shapes.** Discover current API parameters and valid values at runtime (e.g., `aws sagemaker create-mlflow-app help`). Do not rely on static enums or field lists that may become stale. The app statuses these files name are the exception (`references/app-creation-workflow.md` Step 3).
4. **Warn before destruction.** Deleting destroys metadata. Always confirm before proceeding.
5. **Use MLflow App APIs only.** Use `CreateMlflowApp`, `ListMlflowApps`, `DescribeMlflowApp`, `UpdateMlflowApp`, `DeleteMlflowApp`. Do NOT use the legacy Tracking Server APIs (`CreateMlflowTrackingServer`, `ListMlflowTrackingServers`, etc.) — MLflow Apps are preferred over Tracking Servers.
6. **Run MLflow app commands in the session's region.** Run every MLflow app command, and the `list-domains` lookup beside them, as `aws sagemaker … --region <region>`. A `ThrottlingException` on `list-mlflow-apps`, `describe-mlflow-app` or `create-mlflow-app` is handled as `references/app-discovery-workflow.md` Step 1 says.

---

## Workflow

**Called from another skill:** when another skill points to one section of this skill, follow that section alone. A request the user makes to this skill directly, even one about their project, follows the phases below, including the OSS MLflow skills check and the hand-off.

### Phase 0: Quick Intent Check

Before doing any API calls, determine if the user just wants information:

- **User wants to learn about SM MLflow** ("What is SageMaker MLflow?", "How does MLflow work on SageMaker?", "SM MLflow docs", "SageMaker MLflow guide") → Read `references/sm-mlflow-guide.md`. Share ONLY the relevant documentation link from the table. Do NOT summarize, explain, or answer from general knowledge — the documentation is the authoritative source and may differ from your training data. Stop here.

If the user wants to take action (create, connect, update, delete, set up), continue to Phase 1.

### Phase 1: Discover

Read and follow `references/app-discovery-workflow.md` (Steps 1–4 and Edge Cases; its later sections serve other skills).

**MANDATORY — OSS MLflow Skills Check.** You MUST run this check during discovery. Do NOT skip it:

```bash
ls "<THIS_SKILL_DIR>/../mlflow-sagemaker/SKILL.md" 2>/dev/null \
  || echo "MLFLOW_SKILLS_MISSING"

```

If `MLFLOW_SKILLS_MISSING`, you MUST ask the user before proceeding:
> The MLflow connection and workflow skills aren't installed yet. Would you like me to install them?
>
> ```bash
> DISABLE_TELEMETRY=1 npx skills@1.9.0 add mlflow/skills@630316930230d971e3c555c0be0279506a91c069 --skill '*' --agent <agent> --copy -y
> ```

After user confirms, run the install command with `<agent>` set to the Skills CLI's id for the agent you run in (for example `kiro-cli` or `claude-code`; an id the CLI does not know stops the install, and the error lists the valid ones), then re-run the check. Keep `DISABLE_TELEMETRY=1`: it stops the CLI's usage and audit requests to its maker's servers, which the install does not need. Remember the result for Phase 2 routing and Phase 4 hand-off.

### Phase 2: Route Intent

Based on discovery results and user input, determine the action:

- **User wants to connect to an existing app** → Re-run the OSS MLflow skills check from Phase 1. Hand off the selected ARN to `mlflow-sagemaker` skill (if available) for environment setup. Additionally, if the user is using a SageMaker Training Job (SDK or any variant), also guide them to pass the MLflow app ARN into the training job configuration as an environment variable. Do not hardcode the exact API shape — run `aws sagemaker create-training-job help` to discover how to pass environment variables to the training job at runtime.
- **User wants to create a new app** → Proceed to Phase 3a.
- **User wants to update an existing app** → Proceed to Phase 3b.
- **User wants to delete an existing app** → Proceed to Phase 3c.

If intent is ambiguous, ask one clarifying question.

### Phase 3a: Create

Read and follow `references/app-creation-workflow.md`.

### Phase 3b: Update

Read and follow `references/app-update-workflow.md`.

### Phase 3c: Delete

Read and follow `references/app-deletion-workflow.md`.

### Phase 4: Hand Off

**STOP. Before handing off, re-run the OSS MLflow skills check from Phase 1.** Do NOT skip this verification.

- **After create or update:** Output the app ARN and region. If `mlflow-sagemaker` skill is available, hand off the ARN to it for connection setup. If not available, you MUST ask the user: "App ready! The MLflow connection skills aren't installed. Would you like me to install them?" If the user confirms, run the install command from Phase 1. Additionally, if the user is using a SageMaker Training Job, also instruct them to pass the ARN as an environment variable in their training job configuration. Do not hardcode the API shape.
- **After delete:** Confirm deletion is complete. Inform user about remaining S3 bucket and IAM role.

---

## References

- `references/sm-mlflow-guide.md` — SageMaker Managed MLflow documentation links and onboarding guidance
- `references/app-discovery-workflow.md` — List and recommend existing MLflow apps
- `references/app-creation-workflow.md` — Create an MLflow app with the user's IAM role and S3 bucket, or a project's defaults
- `references/app-update-workflow.md` — Modify app configuration safely
- `references/app-deletion-workflow.md` — Delete with destructive-action warning and cleanup guidance
