# App Update Workflow

Guides safe updates to an existing MLflow app's configuration.

> **IMPORTANT:** Use only `sagemaker:UpdateMlflowApp`. Do NOT use `UpdateMlflowTrackingServer` (legacy).

## Step 1: Identify Target App

- If user provided an ARN: use it directly
- If not: run the discovery workflow (`references/app-discovery-workflow.md`), ask user to pick an app

## Step 2: Show Current Configuration

Run `aws sagemaker describe-mlflow-app --arn <arn> --region <region>`. Present the updatable fields with their current values.

Discover which fields are updatable on the `UpdateMlflowApp` API at runtime — do not hardcode a static field list.

Ask: "Which field would you like to update?"

## Step 3: Confirm the Change

- Ask user for the new value
- Discover valid values for the field if applicable
- Present confirmation: "Change `{field}` from `{old_value}` to `{new_value}`?"
- Do not proceed without explicit confirmation

## Step 4: Apply and Verify

- Run `aws sagemaker update-mlflow-app --arn <arn> --region <region>` with the updated field
- Poll: run `aws sagemaker describe-mlflow-app --arn <arn> --region <region>` in a loop (every minute) until status returns to `Updated` (update triggers `Updating` status)
- If `UpdateFailed`: stop polling, report it (the response gives no reason), and show the configuration the describe call returned so the user sees what took effect.
- Timeout: 10 minutes. If exceeded, warn user and suggest checking Console.
- Once `Updated`: verify the field value matches the requested change
- Confirm to user: "{field} updated successfully."

## Error Handling

| Error | Resolution |
|---|---|
| `ConflictException` | Another update is in progress. Wait 30 seconds, then retry. |
| `AccessDeniedException` | "You need `sagemaker:UpdateMlflowApp` permission." |
| `ResourceNotFound` | "This app no longer exists." |
| `ValidationException` | Look up valid values and present them to the user. |
