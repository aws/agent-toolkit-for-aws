# Answer format

Each recipe lists read calls (changes: [write safety](write-safety.md)). Run them with the AWS MCP server or the AWS CLI (forms in the
lookups reference). Call `notifications` and `notificationscontacts` operations in `CONTROL_REGION`: `us-east-1` (`eusc-de-east-1` in the AWS European
Sovereign Cloud; chat channel reads: `us-east-2`), except `ListNotificationEvents` and
`GetNotificationEvent`: call those in the hub the console reads from (SKILL.md). Follow pagination to the end
before you count or say "none". If a call fails, keep going with the others and say what you
couldn't check, except for `AccessDenied` or a sign-in error: report it as write safety's Failure
modes say, and never look for, switch to or retry with other credentials. If the AWS tool itself fails or its call is denied (not an AWS error), say what
you couldn't check and why, from the error; don't run the call again through a shell, a local AWS CLI
or another tool: it can run with other credentials and outside the AWS MCP server's guardrails. After
a failed or timed-out write, read the resource back and report ([write safety](write-safety.md)); run
the write again only in a fresh plan, after a new yes, and never with another tool. In a shell, add `--no-cli-pager` to AWS CLI commands.

## How to show a list

- One Markdown table per list (delivery channels: one per type that has rows), at most 10 rows
  unless the customer asks for all, newest first. Use the column names given in each recipe, in that order.
- **Table title:** a short, fixed name in sentence case, at most three words, with no count or time
  range, using the official term ("Notifications", "AWS managed notifications",
  "User configured notifications", "Notification configurations", "Emails", "Mobile devices",
  "Chat channels", "Notification hubs"; never "Managed notifications"). Write it as a bold line
  above the table, never as a table row; the table's header row holds the column names.
- The table owns the data; your text owns what it means. Don't repeat rows in prose. Do give the
  headline (the count, the source, the verdict) and anything the customer would miss in the table.
  The answer ends after the table, or after the recipe's required line: no advice, no next step.
  - Bad: "You got: 1. CloudWatch alarm HighCPU in ALARM at 17:58, 2. CloudWatch alarm HighCPU OK at
    18:20 …"
  - Good: "2 notifications in the last hour, both from one CloudWatch alarm (HighCPU), which went into
    ALARM and recovered 22 minutes later."
- **0 rows:** no table; say it ("No notifications in the last 7 days in the Regions checked: …").
- Answer shape: one sentence that answers; the window line ("Window checked: \<start> to \<end> UTC");
  the count with the most notable items; the table; the required line, if any. Say "the 10 newest"
  for a partial list.

## Showing values
How to present values in tables and sentences, including error text.

- Names first: show each resource's name (if it has no name, its ARN). In a table, a cell holds one
  value, so the name cell holds only the name; never put HTML such as `<br>` in an answer (many AI
  tools show it as text). Give the ARN or ID (customers use them in the CLI) as its own last column
  only when the customer asks for it or two rows share a name; for one resource, on its own line
  under the details.
- Account IDs and OU IDs: show them as the API returns them.
- Email addresses: show them in full, as the API returns them; they're the customer's own account
  data. If the host's own privacy policy says to mask personal data, follow the host's policy.
- Text for a ticket or support case: when the customer asks for it,
  mask account IDs (`<account-id>`), ARNs (`<arn>`) and email addresses (`<email>`) in that copy.
- Secrets: never show email activation codes, credentials or session tokens.
- Raw API values: in prose and tables, show only the console words from
  [Display names](#display-names), never the raw value next to them (write "Receive within 5 minutes",
  not "SHORT, i.e. Receive within 5 minutes"). Keep raw values in commands, code and CloudFormation
  templates.

## Display names
Use these words in prose and tables.

| Raw value | Show |
|---|---|
| Configuration `status`: `ACTIVE`, `PARTIALLY_ACTIVE`, `INACTIVE`, `DELETING` | Active, Partially active, Inactive, Deleting |
| Hub `statusSummary.status`: `ACTIVE`, `REGISTERING`, `DEREGISTERING`, `INACTIVE` | Active, Registering, Deregistering, Inactive |
| `aggregationDuration`: `NONE`, `SHORT`, `LONG` | Details: **None**, **Receive within 5 minutes**, **Receive within 12 hours**. Create or edit steps: **Do not aggregate**, **Receive within 5 minutes (recommended)**, **Receive within 12 hours**. There's no "Receive immediately" |
| Email contact `status`: `active`, `inactive` | Active, Pending (the console's **Verification status**) |
| Account contact: `ACCOUNT_PRIMARY`, `ACCOUNT_ALTERNATE_OPERATIONS`, `_BILLING`, `_SECURITY` | Primary (root email), Operations, Billing, Security |
| Category ID in the ARN: `AWS-Health`, `AWS-MP-Buyer`, `AWS-Partner-Central`, `AWS-BCM` | AWS Health, AWS Marketplace buyer, AWS Partner Central, AWS Billing and Cost Management |
| `source`: `aws.health`, `aws.cloudwatch`, `aws.ec2`, `aws.backup`, `aws.guardduty`, `aws.signin` … | AWS Health, Amazon CloudWatch, Amazon EC2, AWS Backup, Amazon GuardDuty, AWS Management Console Sign-in (the official service name; the console's picker shows short names such as EC2; never the raw source) |
| Region code, for example `us-east-1` | US East (N. Virginia) (console Region name) |

## Response fields
`ListManagedNotificationEvents` (`.managedNotificationEvents[]`) and `ListNotificationEvents`
(`.notificationEvents[]`) items have these fields. There is **no** `notificationEventSummary` or
`eventSummary`.

- what: `.notificationEvent.messageComponents.headline`
- service: `.notificationEvent.sourceEventMetadata.source`; event type: `.notificationEvent.sourceEventMetadata.eventType`
- Region: `.notificationEvent.sourceEventMetadata.eventOriginRegion`
- status: `.notificationEvent.eventStatus` (HEALTHY / UNHEALTHY, as the source event reports it); kind: `.notificationEvent.notificationType`
- when: `.creationTime`
- which configuration (user configured only): `.notificationConfigurationArn`; which category (AWS managed): `.managedNotificationConfigurationArn`
- aggregated events: `.aggregationEventType` (`AGGREGATE`) and `.aggregationSummary.eventCount`

Other list responses:

- `ListNotificationConfigurations` → `.notificationConfigurations[]`: `name`, `description`, `status`, `aggregationDuration`, `creationTime`, `subtype`, `arn`. No service or event type.
- `ListEventRules` → `.eventRules[]`: `source`, `eventType`, `regions`, `eventPattern` (JSON string), `statusSummaryByRegion`.
- `ListNotificationHubs` → `.notificationHubs[]`: `notificationHubRegion`, `statusSummary.status`, `creationTime`.
- `ListChannels` → `.channels[]`: channel ARN strings (not objects). Match email ARNs to `ListEmailContacts` `.emailContacts[].arn` for the name and status.
- `ListEmailContacts` → `.emailContacts[]`: `name`, `address`, `status`.
- `ListManagedNotificationChannelAssociations` → `.channelAssociations[]`: `channelIdentifier`, `channelType`, `overrideOption`, `isSensitiveEventsSubscribed`.
