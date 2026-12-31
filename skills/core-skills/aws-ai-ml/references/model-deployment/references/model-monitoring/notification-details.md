# Alarm Notifications

Read when selecting a notification topic or email for the alarm workflow. Check conversation context and project files first. CloudWatch, SNS and KMS use the verified region.

## Discover the topic and key

Prefer a topic ARN already in context. If none is available, list at most 20 topics with `aws sns list-topics --region <region> --max-items 20 --output json` and disclose any continuation token; an incomplete listing does not prove absence. Inspect relevant candidates with `aws sns get-topic-attributes --topic-arn <arn> --region <region> --query 'Attributes.{Key:KmsMasterKeyId,Policy:Policy}' --output json`. Report encrypted, unencrypted or unreadable; an ARN alone establishes no encryption state. The alarm caller policy can grant the read on each candidate separately.

Skip AWS-managed aliases (`alias/aws/` or `:alias/aws/` in an ARN) before describing a key: [DescribeKey](https://docs.aws.amazon.com/kms/latest/APIReference/API_DescribeKey.html) can create an AWS-managed key for an unbound AWS alias. These aliases do not supply the customer-managed key that CloudWatch notifications need.

For another encrypted topic, run `aws kms describe-key --key-id <KmsMasterKeyId> --region <region>` and read its key ARN, manager, state, spec and usage. Recommend an enabled symmetric customer-managed key in this account and region, then confirm the topic and resolved key ARN. An AWS-managed key identified by its metadata needs another topic choice; a denied read leaves the choice unverified.

For email:

- Recommend a topic name, derive its exact ARN from the verified partition/account/region and inspect it with `aws sns get-topic-attributes --topic-arn <derived-arn> --region <region>` for reuse or creation, then confirm before filling `[SNS_TOPIC_NAME]`. This selected-name read does not require `ListTopics`. Use the exact-ARN caller grants in `minimum_iam_policy.md` § Setting up alarms.
- Creating an unencrypted topic has no validated workflow here; follow the alarm workflow's Out of Scope guidance. A new encrypted topic uses a confirmed customer-managed key.
- Prefer a key id/ARN already supplied in conversation or project context. Otherwise list at most 20 candidates with `aws kms list-aliases --region <region> --max-items 20`, or `aws kms list-keys --region <region> --max-items 20` when no suitable alias is present. Skip AWS-managed aliases and disclose any continuation token.
- Inspect only a relevant subset with metadata-read permission, then recommend and confirm a suitable returned key ARN for `[SNS_KMS_KEY_ID]`; ask the user only when a required choice or permission remains missing. An incomplete listing does not establish that no suitable key exists.
- An existing unencrypted topic may be reused only with explicit approval and `[ALLOW_UNENCRYPTED_TOPIC]` `True`. The default is `False`; the template checks actual encryption and never changes an existing topic's key or creates an unencrypted topic.

The named-variable path is the only email input: `os.environ["ALARM_NOTIFY_EMAIL"]` is read at execution. Ask the user to export that named variable in the script's shell, or before launching the notebook kernel; alarm-workflow.md Step 2 owns recipient confirmation without echoing it. Never put the address in a notebook cell, generated file or run-log entry.

## Check policies and disclose delivery

Read the selected key policy with `aws kms get-key-policy --key-id <key-arn> --policy-name default --region <region>`.

- SNS publishing and the key policy must authorize CloudWatch. A custom service-principal grant should restrict `aws:SourceArn` to the alarm and `aws:SourceAccount` to this account where supported.
- The KMS grant for `cloudwatch.amazonaws.com` needs `kms:GenerateDataKey*` and `kms:Decrypt`. Report publisher grants and missing source restrictions as advice; the user decides whether to change a policy.
- Do not call a working default SNS policy invalid merely because it lacks those hardening conditions.

Use the [CloudWatch notification guide](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Notify_Users_Alarm_Changes.html) and [SNS key-management guide](https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html) for the policy details. Key discovery needs read permissions; publisher encryption permissions belong to the publishing principal. The put template publishes no message. Use minimum_iam_policy.md for its API-call grants and validation limits.

A denied or ambiguous policy read leaves delivery unverified. Report that before approval and let the user choose to resolve access first or create the alarm with that limitation. This reference has no tested policy-editing or key-creation procedure; disclose that boundary and assist from general AWS knowledge if needed.

The alarm notifies on transition to `ALARM`, rather than recovery. Its message contains alarm identifiers, description, metric/dimensions, state and reason; it contains no inference request or response. Creating the alarm proves neither delivery nor a confirmed email subscription. A new or still-pending email subscription sends a confirmation request immediately; that message cannot be recalled.

## Independent effects and cleanup

The alarm, topic and subscription remain independently. `CreateTopic` is idempotent and its returned ARN does not establish new ownership. A confirmed subscription returned by `Subscribe` already existed; do not remove it as this run's undo. A pending email subscription requires recipient confirmation and cannot be unsubscribed using its pending marker.

An address on a shared topic receives everything it publishes. Never delete a shared topic to undo one address. Before separate confirmation, show ownership, affected recipients and applicable SNS request costs from [SNS pricing](https://aws.amazon.com/sns/pricing/). Deleting a topic permanently removes its subscriptions; recreation does not recover them. An unsubscribed email address needs a new subscription and recipient confirmation. These operations cannot be undone by restoring the alarm. Cleanup uses these commands and the extra grants in minimum_iam_policy.md § Scoping Notes:

- Delete an owned topic with `aws sns delete-topic --topic-arn <owned-topic> --region <region>`.
- Remove a confirmed subscription with `aws sns unsubscribe --subscription-arn <subscription-arn> --region <region>`.
- Find confirmed subscription ARNs with `aws sns list-subscriptions-by-topic --topic-arn <topic> --region <region> --query 'Subscriptions[].[SubscriptionArn,Protocol]'`.
