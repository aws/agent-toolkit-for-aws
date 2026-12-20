# Cost Alerts for Aurora DSQL

Alert when a cluster's hourly DPU usage nears the hourly share of a monthly budget. This is a
warning for one cluster's DPU usage: it notifies but does not cap spending. To explain or reduce a
cluster's cost, first compare the DPU components and `ClusterStorageSize` over the period; use
Workflow 13 only if query activity drove it, then confirm the saving in `TotalDPU`. See
[How billing works in Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/billing-metering.html)
and [Create a CloudWatch alarm based on a static threshold](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/ConsoleAlarms.html).

Ask the user for the cluster ID, its Region, the monthly budget in USD, whether that budget covers
only this cluster's DPU usage or also its storage and other Regions, whether the cluster has CDC
streams (or check with `ListStreams`), and the notification email.

## Metric

`TotalDPU` in namespace `AWS/AuroraDSQL`, dimension `ClusterId`, is the cluster's billed DPU
usage. Storage is billed separately and is not included. **MUST** use the `Sum` statistic.

## Threshold

The alarm evaluates one hour at a time, so the threshold is in DPUs per hour and comes from the
part of the monthly budget, in USD, left for this cluster's DPU usage. If the budget also covers
storage, first subtract the storage cost (`ClusterStorageSize`, reported in bytes, converted to
GiB x the per-GiB-month rate). If it is shared across Regions, split the remainder between them;
writes replicated to peers are billed as `MultiRegionWriteDPU` in the Region where they originate,
so the writing Region needs the larger share. For total spend, including charges billed outside
Aurora DSQL, pair the alarm with AWS Budgets.

```
threshold = DPU budget (USD) / per-DPU rate (USD per DPU) / 730 hours x 0.8
```

The per-DPU rate varies by Region — get it from
[Aurora DSQL pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/).

## Create the Alarm

1. Create an encrypted SNS topic. Alarm messages carry the account ID and cluster ID, so the topic
   **MUST** use SSE-KMS with a customer managed key, which has a monthly charge (see
   [AWS KMS pricing](https://aws.amazon.com/kms/pricing/)). The AWS managed key `alias/aws/sns`
   does not work: CloudWatch cannot use it, and the alarm fails to notify. Append this statement
   to the key's existing policy — `put-key-policy` replaces the whole policy:

   ```json
   {
     "Sid": "AllowDsqlCostAlarm",
     "Effect": "Allow",
     "Principal": {"Service": "cloudwatch.amazonaws.com"},
     "Action": ["kms:Decrypt", "kms:GenerateDataKey*"],
     "Resource": "*",
     "Condition": {
       "StringEquals": {"aws:SourceAccount": "ACCOUNT_ID"},
       "ArnLike": {"aws:SourceArn": "arn:aws:cloudwatch:REGION:ACCOUNT_ID:alarm:DSQL-Hourly-DPU-Budget-Warning-*"}
     }
   }
   ```

   Then create the topic, allow only these alarms to publish, and subscribe the email. Setting
   `Policy` replaces the topic's whole policy, which is intended for the topic you just created;
   on a topic that already existed, append this statement to its current policy instead. The
   email **MUST** be a monitored address the user confirms, such as a team or on-call list, not a
   personal address. The recipient must confirm the subscription.

   ```bash
   aws sns create-topic --name dsql-cost-alerts --region REGION \
     --attributes KmsMasterKeyId=KMS_KEY_ARN
   aws sns set-topic-attributes --region REGION \
     --topic-arn arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts \
     --attribute-name Policy --attribute-value '{
       "Version": "2012-10-17",
       "Statement": [{
         "Sid": "AllowDsqlCostAlarm",
         "Effect": "Allow",
         "Principal": {"Service": "cloudwatch.amazonaws.com"},
         "Action": "sns:Publish",
         "Resource": "arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts",
         "Condition": {
           "StringEquals": {"aws:SourceAccount": "ACCOUNT_ID"},
           "ArnLike": {"aws:SourceArn": "arn:aws:cloudwatch:REGION:ACCOUNT_ID:alarm:DSQL-Hourly-DPU-Budget-Warning-*"}
         }
       }]
     }'
   aws sns subscribe --region REGION --protocol email --notification-endpoint EMAIL \
     --topic-arn arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts
   ```

2. Create the alarm, named `DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID` to match the policies
   above. `put-metric-alarm` overwrites an alarm with the same name, so each cluster needs its own.
   For another cluster in the same Region, run only this step — the topic and key already allow
   it. In the console: cluster **Summary** tab, **Usage and cost** panel, **Create alarm** — it
   prefills `TotalDPU`, the namespace and `ClusterId`; set **Sum**, a 1-hour period, the threshold
   and the topic from step 1, not a new one. Or with the AWS CLI:

   ```bash
   aws cloudwatch put-metric-alarm --region REGION \
     --alarm-name DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID \
     --namespace AWS/AuroraDSQL --metric-name TotalDPU \
     --dimensions Name=ClusterId,Value=CLUSTER_ID \
     --statistic Sum --period 3600 --evaluation-periods 1 --datapoints-to-alarm 1 \
     --threshold THRESHOLD --comparison-operator GreaterThanThreshold \
     --treat-missing-data notBreaching \
     --alarm-actions arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts \
     --ok-actions arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts
   ```

3. Verify the setup. `describe-alarms` must show the alarm on `CLUSTER_ID` with the topic in its
   actions, and `list-subscriptions-by-topic` must show the email confirmed, not
   `PendingConfirmation`. Then test delivery now rather than at the first real breach: tell the
   user this sends a test email (and possibly an OK email when the alarm returns to its real
   state, usually within seconds), then force the alarm into `ALARM` with `set-alarm-state`, which
   needs `cloudwatch:SetAlarmState`; if `describe-alarms` shows `ALARM`, set it to `OK` first.
   `describe-alarm-history` since `START` must then show `Successfully executed action` with
   `NewStateValue` `ALARM`. An SNS or KMS authorization error there means the key or topic
   policy from step 1 does not allow this alarm.

   ```bash
   aws cloudwatch describe-alarms --region REGION \
     --alarm-names DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID
   aws sns list-subscriptions-by-topic --region REGION \
     --topic-arn arn:aws:sns:REGION:ACCOUNT_ID:dsql-cost-alerts
   START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
   aws cloudwatch set-alarm-state --region REGION \
     --alarm-name DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID \
     --state-value ALARM --state-reason "Delivery test"
   aws cloudwatch describe-alarm-history --region REGION \
     --alarm-name DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID --history-item-type Action \
     --start-date "$START"
   ```

   Then tell the user what the alarm covers — this cluster's hourly DPU usage — and what it does
   not: storage, other Regions, CDC streams and month-to-date spend. It notifies but does not cap
   spending.

## Limits

- The alarm checks single hours, not month-to-date spend: a spiky hour can alarm while the month
  stays under budget. Use AWS Budgets for cumulative spend.
- Multi-Region clusters: repeat steps 1–3 in each Region — the key, topic and alarm are regional
  — on that Region's cluster ID, with that Region's share of the budget.
- CDC: `StreamDPU` is per stream (dimensions `ClusterId` and `StreamId`) — add a separate alarm
  for each stream, named `DSQL-Hourly-DPU-Budget-Warning-CLUSTER_ID-STREAM_ID` so the key and
  topic policies allow it.
