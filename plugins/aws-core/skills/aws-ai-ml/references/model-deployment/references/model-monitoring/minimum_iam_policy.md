# Minimum IAM Policy

The model-monitoring sub-workflows call the SageMaker API, and the alarm sub-workflow CloudWatch, SNS and KMS, as the user, so this document lists the **caller's** permissions. They are distinct from the **monitoring role**: the IAM role, in the same account, that every configuration names as its `RoleArn` and that the monitoring service assumes to run the scheduled evaluations. Replace `REGION` and `ACCOUNT_ID` in the inline examples with the endpoint's region and the caller's account ID, and `PARTITION` with the region's partition (`aws` in commercial Regions; `boto3.Session().get_partition_for_region(REGION)` returns it). The JSON output templates below use bracketed tokens for these same values.

## Reading monitoring configurations

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListMonitoringConfigs",
      "Effect": "Allow",
      "Action": "sagemaker:ListModelMonitorConfigs",
      "Resource": "*"
    },
    {
      "Sid": "GetMonitoringConfig",
      "Effect": "Allow",
      "Action": "sagemaker:GetModelMonitorConfig",
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:model-monitor-config/*"
    },
    {
      "Sid": "ListEndpoints",
      "Effect": "Allow",
      "Action": "sagemaker:ListEndpoints",
      "Resource": "*"
    },
    {
      "Sid": "ResolveInferenceComponent",
      "Effect": "Allow",
      "Action": "sagemaker:DescribeInferenceComponent",
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:inference-component/*"
    },
    {
      "Sid": "ReadEndpoint",
      "Effect": "Allow",
      "Action": "sagemaker:DescribeEndpoint",
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:endpoint/*"
    }
  ]
}
```

## Turning monitoring on

The create sub-workflow needs the reading permissions above plus these. Its criteria discovery and pre-check reads additionally need `../../../eval-criteria/references/criteria-permissions.md`; that reference also owns the grants for authoring criteria.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "CreateMonitoringConfig",
      "Effect": "Allow",
      "Action": [
        "sagemaker:CreateModelMonitorConfig",
        "sagemaker:AddTags"
      ],
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:model-monitor-config/*"
    },
    {
      "Sid": "PassMonitoringRole",
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:PARTITION:iam::ACCOUNT_ID:role/MONITORING_ROLE_PATH_AND_NAME",
      "Condition": {
        "StringEquals": { "iam:PassedToService": "sagemaker.amazonaws.com" }
      }
    },
    {
      "Sid": "FindTheProjectLink",
      "Effect": "Allow",
      "Action": [
        "sagemaker:ListContexts",
        "sagemaker:ListAssociations"
      ],
      "Resource": "*"
    },
    {
      "Sid": "LinkEndpointToProject",
      "Effect": "Allow",
      "Action": "sagemaker:AddAssociation",
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:context/*"
    }
  ]
}
```

## Diagnosing monitoring

The diagnosis sub-workflow's script needs the reading permissions above plus these read-only grants and the exact criteria read in `../../../eval-criteria/references/criteria-permissions.md`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListLogGroups",
      "Effect": "Allow",
      "Action": "logs:DescribeLogGroups",
      "Resource": "arn:PARTITION:logs:REGION:ACCOUNT_ID:log-group:*"
    },
    {
      "Sid": "ReadEndpointLogGroups",
      "Effect": "Allow",
      "Action": "logs:DescribeLogStreams",
      "Resource": "arn:PARTITION:logs:REGION:ACCOUNT_ID:log-group:/aws/sagemaker/Endpoints/*"
    },
    {
      "Sid": "ReadMonitoringRole",
      "Effect": "Allow",
      "Action": "iam:GetRole",
      "Resource": "arn:PARTITION:iam::ACCOUNT_ID:role/MONITORING_ROLE_PATH_AND_NAME"
    }
  ]
}
```

## Changing or turning monitoring off

The change sub-workflow's templates need the reading permissions above plus these. Offering, reading or authoring criteria, including the update template's new-ARN availability check, additionally needs `../../../eval-criteria/references/criteria-permissions.md`. Its pre-change alarm check needs `DiscoverMetricAlarms` from [alarm-discovery-policy.json](../../code_templates/alarm-discovery-policy.json), only `ReadAlarms` and `ReadMetricAvailability` from [alarm-policy.json](../../code_templates/alarm-policy.json), and § Reading monitoring results' Logs grants for the quality namespace. Scope each `ReadAlarms` grant to the inspected alarm; this check needs no alarm write grant.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ChangeOrDeleteMonitoringConfig",
      "Effect": "Allow",
      "Action": [
        "sagemaker:UpdateModelMonitorConfig",
        "sagemaker:DeleteModelMonitorConfig"
      ],
      "Resource": "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:model-monitor-config/*"
    },
    {
      "Sid": "PassNewMonitoringRole",
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": "arn:PARTITION:iam::ACCOUNT_ID:role/MONITORING_ROLE_PATH_AND_NAME",
      "Condition": {
        "StringEquals": { "iam:PassedToService": "sagemaker.amazonaws.com" }
      }
    }
  ]
}
```

## Reading monitoring results

The results sub-workflow's queries read only CloudWatch; they need no SageMaker permission (its Step 1 lookups are the reading block's). `logs:StartQuery` cannot be limited to one stream, so this grant also lets the caller query the captured prompts and responses, and the model server's own logs, in every endpoint's log groups in the account and Region (the scoping note narrows it to one endpoint):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListLogGroups",
      "Effect": "Allow",
      "Action": "logs:DescribeLogGroups",
      "Resource": "arn:PARTITION:logs:REGION:ACCOUNT_ID:log-group:*"
    },
    {
      "Sid": "QueryResultRecords",
      "Effect": "Allow",
      "Action": [
        "logs:DescribeLogStreams",
        "logs:StartQuery"
      ],
      "Resource": "arn:PARTITION:logs:REGION:ACCOUNT_ID:log-group:/aws/sagemaker/Endpoints/*"
    },
    {
      "Sid": "ReadQueryResultsAndMetrics",
      "Effect": "Allow",
      "Action": [
        "logs:GetQueryResults",
        "cloudwatch:GetMetricStatistics"
      ],
      "Resource": "*"
    }
  ]
}
```

### Named-trace reads through CloudWatch Omni (optional)

§ Named traces of [results-workflow.md](results-workflow.md) reads the traces a request names through CloudWatch Omni first, in one query without a log-group lookup, and finds there only what the account forwards to the CloudWatch Dataset (the CloudWatch Dataset item of `../../../endpoint_tracing_prerequisites.md`). Offer these statements only when the user asks for that read. They are broader than the Logs grants above: `cloudwatch:GetRecords` on the `default` dataset reads any log record the account forwards to CloudWatch Omni, not only the endpoints' log groups. Without them, every Omni call is denied and the sub-workflow reads the same records through the Logs grants above:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "QueryNamedTracesInOmni",
      "Effect": "Allow",
      "Action": [
        "cloudwatch:StartTelemetryQuerySession",
        "cloudwatch:StopTelemetryQuerySession",
        "cloudwatch:GetTelemetryQueryResults"
      ],
      "Resource": "*",
      "Condition": { "StringEquals": { "aws:RequestedRegion": "REGION" } }
    },
    {
      "Sid": "ReadResultRecordsInOmni",
      "Effect": "Allow",
      "Action": "cloudwatch:GetRecords",
      "Resource": "arn:PARTITION:cloudwatch:REGION:ACCOUNT_ID:dataset/default"
    }
  ]
}
```

## Putting flagged traces into a dataset

The trace-dataset template reads the records with the Logs grants of § Reading monitoring results (all but `cloudwatch:GetMetricStatistics`; the log-group resources must cover every group in the template's `LOG_GROUPS`). Registering the dataset through the SDK then needs the grants below: the SDK uploads the file to the default SageMaker bucket, reads the current version's file when adding to a dataset, and imports the new version into the account's AI Registry hub:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadAndImportDatasetVersions",
      "Effect": "Allow",
      "Action": [
        "sagemaker:DescribeHub",
        "sagemaker:DescribeHubContent",
        "sagemaker:ImportHubContent",
        "sagemaker:AddTags"
      ],
      "Resource": [
        "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:hub/*",
        "arn:PARTITION:sagemaker:REGION:ACCOUNT_ID:hub-content/*/DataSet/*"
      ]
    },
    {
      "Sid": "ReadAndWriteDatasetFiles",
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:PutObject",
        "s3:AbortMultipartUpload"
      ],
      "Resource": "arn:PARTITION:s3:::sagemaker-REGION-ACCOUNT_ID/datasets/*"
    },
    {
      "Sid": "CheckProjectLink",
      "Effect": "Allow",
      "Action": "sagemaker:ListArtifacts",
      "Resource": "*"
    }
  ]
}
```

## Setting up alarms

Use [alarm-policy.json](../../code_templates/alarm-policy.json) for a put, or [alarm-delete-policy.json](../../code_templates/alarm-delete-policy.json) for a delete. Generate only the requested policy files under `<project-dir>/specs/iam/`, with a distinct filename for each alarm and principal. Inspect the proposed destinations before confirming them with the principal, resources and access changes. If a destination exists, propose a free filename or include its backup and replacement in that approval; never silently overwrite it. Attaching a policy needs its own approval. A standalone read uses only `ReadAlarms`. Add only the optional files for the confirmed path below.

Replace every bracketed token in these policy templates using this table:

| Placeholder        | Source and format                                                                                                                                                                                                 | Example                                                                       |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| `[PARTITION]`      | SDK partition for the verified region, from `boto3.Session().get_partition_for_region(REGION)`                                                                                                                    | `aws`                                                                         |
| `[REGION]`         | Verified AWS region                                                                                                                                                                                               | `us-west-2`                                                                   |
| `[ACCOUNT_ID]`     | Verified 12-digit account id                                                                                                                                                                                      | `123456789012`                                                                |
| `[ALARM_NAME]`     | Confirmed CloudWatch alarm name                                                                                                                                                                                   | `claims-quality-pass-rate`                                                    |
| `[ENDPOINT_NAME]`  | Chosen SageMaker endpoint name                                                                                                                                                                                    | `claims-endpoint`                                                             |
| `[SNS_TOPIC_NAME]` | Confirmed SNS topic name, taken from its ARN when existing                                                                                                                                                        | `sagemaker-quality`                                                           |
| `[SNS_TOPIC_ARN]`  | Existing topic: exact confirmed ARN returned by SNS. Topic to create: ARN derived from verified partition/account/region and `[SNS_TOPIC_NAME]`, as [notification-details.md](notification-details.md) prescribes | `arn:aws:sns:us-west-2:123456789012:sagemaker-quality`                        |
| `[KMS_KEY_ARN]`    | Key ARN returned by `DescribeKey`                                                                                                                                                                                 | `arn:aws:kms:us-west-2:123456789012:key/12345678-1234-1234-1234-123456789012` |

`PutAlarm` permits only the final confirmed SNS action ARN, including an existing action retained by a replacement. For no `AlarmActions`, replace its condition with `"Null": {"cloudwatch:AlarmActions": "true"}`. The [CloudWatch condition-key reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudwatch.html) defines this multivalued key.

| Confirmed path                       | Additional grants                                                                                                                                                                                                                                                                                                                                                                                                |
| ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Find an existing alarm by its metric | [alarm-discovery-policy.json](../../code_templates/alarm-discovery-policy.json)                                                                                                                                                                                                                                                                                                                                  |
| Serving target                       | [alarm-serving-policy.json](../../code_templates/alarm-serving-policy.json); endpoint/component discovery additionally uses § Reading monitoring configurations                                                                                                                                                                                                                                                  |
| Quality target                       | § Reading monitoring configurations and the Logs statements of § Reading monitoring results                                                                                                                                                                                                                                                                                                                      |
| Discover a topic                     | [alarm-topic-discovery-policy.json](../../code_templates/alarm-topic-discovery-policy.json); grant the notification attribute read separately on each candidate inspected                                                                                                                                                                                                                                        |
| Existing topic ARN                   | [alarm-notification-policy.json](../../code_templates/alarm-notification-policy.json); no listing, creation or subscription                                                                                                                                                                                                                                                                                      |
| Email                                | The notification policy plus [alarm-email-policy.json](../../code_templates/alarm-email-policy.json); a free name additionally needs [notification-create-policy.json](../../code_templates/notification-create-policy.json). Encrypted `CreateTopic` authorization with these scoped caller grants has not been verified; carry that limitation into confirmation and offer an inspected existing topic instead |
| Encrypted topic                      | [alarm-key-policy.json](../../code_templates/alarm-key-policy.json) for its selected key's metadata and policy                                                                                                                                                                                                                                                                                                   |
| Choose among keys                    | [alarm-key-discovery-policy.json](../../code_templates/alarm-key-discovery-policy.json); grant `kms:DescribeKey` separately on each candidate ARN inspected before selection                                                                                                                                                                                                                                     |

Selecting no topic omits notification grants. An explicitly approved unencrypted topic omits key grants. Grant `ReadAlarms` separately for each discovered/recorded alarm inspected, and topic/key reads separately for each candidate.

`DescribeAlarmsForMetric`, `ListTopics`, `ListAliases` and `ListKeys` require `*` for discovery. `ListMetrics` also has a dataset resource type in the [CloudWatch actions reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudwatch.html); these grants cover the standard metric APIs used here.

The [SNS actions reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_sns.html) maps topic creation, attribute reads and subscription to the topic ARN. Creation sends no tags and needs no `sns:TagResource`. Publisher key-use permissions belong to [notification-details.md](notification-details.md), separately from caller reads. On denial, stop and inspect the named action, role boundary and key/topic policy; confirm any additional narrowly scoped grant before another attempt.

## Scoping Notes

- **sagemaker:ListModelMonitorConfigs**, **sagemaker:ListEndpoints**, **sagemaker:ListContexts**, **sagemaker:ListAssociations**, and **sagemaker:ListArtifacts** — List actions cannot be resource-scoped; `*` is required. `ListArtifacts` serves only the `list-artifacts` check the trace-dataset sub-workflow runs after registering a new dataset in a project; leave it out when the project link need not be checked. Criteria discovery grants are in `../../../eval-criteria/references/criteria-permissions.md`.
- **sagemaker:AddAssociation** — With the two lineage List actions above, used only when a project is active: the List actions find whether the endpoint is in the project, and this one links it when it is not. Both ARNs the call takes are contexts, so `context/*` covers it; narrow it to the endpoint's and the project's context ARNs (`list-contexts --source-uri`) to grant one link only. Undoing the link with the `delete-association` command the template prints needs **sagemaker:DeleteAssociation**, which the workflow itself never calls.
- **sagemaker:GetModelMonitorConfig**, **sagemaker:CreateModelMonitorConfig**, **sagemaker:UpdateModelMonitorConfig**, **sagemaker:DeleteModelMonitorConfig** — Replace the trailing `*` with a configuration name to limit any of them to that configuration.
- **iam:PassRole** — Replace `MONITORING_ROLE_PATH_AND_NAME` with the text after `role/` in the monitoring role's ARN, path included (for example `service-role/MyMonitoringRole`). An update needs it only when it names a new role.
- **sagemaker:DescribeEndpoint** — Used by the status check's variant comparison, the create sub-workflow's variant read in Step 1 and its pre-check, and the diagnosis script; narrow `endpoint/*` to the endpoint name. The change and results sub-workflows and quality alarms never call it, so a policy for only those can leave the `ReadEndpoint` statement out; a serving alarm reads its endpoint through `ReadWatchedEndpoint` in [alarm-serving-policy.json](../../code_templates/alarm-serving-policy.json). **sagemaker:DescribeInferenceComponent** — Used only by the input-collection step the sub-workflows share (Step 1 of the status sub-workflow), to find the endpoint an inference component the user names is served on; narrow `inference-component/*` to that component, or leave the statement out when users name endpoints.
- **logs:DescribeLogGroups** — Needs the wildcard log-group ARN; it cannot be narrowed to one group. **logs:DescribeLogStreams** and **logs:StartQuery** — Narrow the resource to `log-group:/aws/sagemaker/Endpoints/ENDPOINT_NAME:*` and `log-group:/aws/sagemaker/Endpoints/ENDPOINT_NAME/traces:*` for one endpoint (each log-group ARN ends in `:*`).
- **logs:GetQueryResults** and **cloudwatch:GetMetricStatistics** — Cannot be resource-scoped; `*` is required. The results sub-workflow reads only the namespace a run's summary names; the permission itself covers every metric.
- **cloudwatch:StartTelemetryQuerySession**, **cloudwatch:StopTelemetryQuerySession** and **cloudwatch:GetTelemetryQueryResults** — The CloudWatch Omni session of § Named traces: each read opens its own session, reads the query's results in it, then stops it. These actions take no resource, so the statement is held to the region instead.
- **cloudwatch:GetRecords** — CloudWatch Omni authorizes `start-telemetry-query` as this action on each logs or traces dataset the query names, not as `cloudwatch:StartTelemetryQuery`, so it is narrowed to the `default` dataset the query reads. That dataset is account-wide, which is why both Omni statements sit in their own optional block.
- **sagemaker:DescribeHub**, **sagemaker:DescribeHubContent**, **sagemaker:ImportHubContent**, and **sagemaker:AddTags** — The import is evaluated against the hub and the dataset's hub content, so both ARNs are granted. To grant one dataset, narrow `DataSet/*` to `DataSet/DATASET_NAME` and `DataSet/DATASET_NAME/*`: the actions reference writes the hub-content resource without a version segment, while the dataset's own ARN ends in its version. The tags are the dataset's `method` keyword and its project tag.
- **sagemaker:CreateHub** — Needed on `hub/*` only in an account that has no AI Registry hub yet: the SDK creates the hub on the first import.
- **sagemaker:DeleteHubContent** — Not granted here. The trace-dataset sub-workflow shows its removal command as an undo; executing it needs this action on the chosen hub, `DataSet/DATASET_NAME` and `DataSet/DATASET_NAME/*`. Criteria removal grants are owned by `../../../eval-criteria/references/criteria-permissions.md`.
- **iam:GetRole** and **iam:SimulatePrincipalPolicy** — Before the import, the SDK checks the execution role it resolves with them (which role, the trace-dataset sub-workflow's `RoleValidationError` row says); a denial of these to the caller only warns, so they are not granted here.
- **s3:GetObject**, **s3:PutObject**, and **s3:AbortMultipartUpload** — The SDK uploads each version's file under `datasets/<name>/` in the default bucket with a managed transfer, which sends a large file in parts and aborts a failed upload with the third action. When adding to a dataset, it reads the current version's file from the location its registration names, so widen `GetObject` to that location for a dataset registered from elsewhere.
- **Graceful degradation** — If `ListEndpoints` or `DescribeInferenceComponent` is denied, the status workflow can still answer for an endpoint the user names explicitly. A denied Hub discovery leaves the candidate list incomplete; recorded candidates still need successful exact-version verification under `../../../eval-criteria/references/registered-criteria-route.md` § Eligibility for selection. A denied exact read leaves status unknown and stops that candidate's selection or authoring. The diagnosis script records each denied read under `errors` and completes the rest; the results sub-workflow's Step 2 says what to hand over for a denied Logs Insights read, and reports any other denied command as missing information; a denied lineage call in the create template only warns, and the configuration is still created. Alarm failures and partial effects follow [alarm-troubleshooting.md](alarm-troubleshooting.md).
- **Optional notification cleanup** — The caller policy omits `sns:DeleteTopic`, `sns:Unsubscribe` and `sns:ListSubscriptionsByTopic`. Grant these on the specific topic only for separately approved cleanup under notification-details.md § Independent effects and cleanup.
