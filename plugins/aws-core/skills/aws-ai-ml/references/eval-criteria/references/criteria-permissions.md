# Criteria Permissions

Use [criteria-bar-policy.json](../code_templates/criteria-bar-policy.json) as the output policy template for the caller's Hub permissions. Replace every bracketed `[PLACEHOLDER]` token with the value below before use. If the user requests a policy file, summarize its grants and output path, get approval, then write the filled template there. Attaching a policy or changing access needs a separate explicit approval.

| Placeholder       | Source, format and example                                                                                                                                                                       |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `[REGION]`        | Verified AWS region, e.g. `us-west-2`                                                                                                                                                            |
| `[ACCOUNT_ID]`    | Verified 12-digit AWS account id, e.g. `123456789012`                                                                                                                                            |
| `[HUB_NAME]`      | Selected Hub content ARN's hub segment, or Step 6c's returned `HubName`; 1–63 letters, digits or hyphens, e.g. `project-hub`. The AI Registry value is a generated token: use the returned value |
| `[CRITERIA_NAME]` | Hub content name, 1–63 letters, digits or hyphens beginning and ending with a letter or digit, e.g. `clinical-triage-bar`; it may differ from the entity's `Name`                                |

Grant each original and proposed new content name separately.

The policy's statements serve different paths:

- `ReadExactCriteria` covers exact-version reads. Omit `ListCriteriaVersions` unless the route needs version listing; a known version needs no listing grant.
- `ReadCriteriaOwnership` reads the versionless name's project tag; omit it when the run log settles ownership.
- `ImportCriteria` covers import; omit it for a view. `TagCriteriaAtImport` grants tag-on-import on both name and version ARN forms; omit it when no project tag is sent.
- `ResolveAiRegistryHub` is needed only when Step 6c must discover the hub. A route that already holds the hub omits it.
- The default example omits discovery. Add [criteria-discovery-policy.json](../code_templates/criteria-discovery-policy.json) only to list candidates in a selected hub; its placeholders use the table above. To inspect a candidate, add `ReadExactCriteria` separately for that returned content name. Listing has no SubType filter, so the agent may need to inspect several JsonDoc candidates, but this policy does not grant wildcard document reads across other projects. A known ARN needs only its exact-name read. Add listing only for hubs the user wants searched.

A custom aggregation adds S3 grants outside this template (`custom-aggregation.md` Step 4): for
the caller, which lists the key to check it is free and then uploads, `s3:ListBucket` on the
bucket and `s3:PutObject` on the aggregator script (the `aggregator.py` object);
for the job's execution role, which loads it, `s3:GetObject` on that script, listed with the
role's other grants in `../../model-evaluation/overview.md` § *Execution role permissions*.

The import template uses an existing hub; it does not create one. If the account has no AI Registry hub, report the lookup failure and help the user establish a hub before importing. Creating a hub is a separate action and needs `sagemaker:CreateHub` on its chosen hub ARN.

The [SageMaker actions reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonsagemaker.html) defines the hub and versionless hub-content resources. The template also includes versioned content ARN patterns as a precaution for reads and imports; it does not assert that every action requires them. `ListTags` reads the versionless name; tag-on-import includes both ARN forms because import authorization may check each. `ListHubs` requires `*`. These requirements may change.

Repointing monitoring additionally needs `../../model-deployment/references/model-monitoring/minimum_iam_policy.md` § Changing or turning monitoring off. Permanent removal needs that document's § Reading monitoring configurations for the regional reference scan, plus this template's exact-version read for the post-delete check. It additionally needs `sagemaker:DeleteHubContent` on the chosen hub and content in both ARN forms. The template omits this destructive action. If it is missing, report it and make no permission change without separate explicit approval.
