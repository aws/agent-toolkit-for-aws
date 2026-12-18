# Event rules

Show results with the [answer format](answer-format.md) rules (tables, cleaning values, display names).

An event rule says which service
(`source`), which event type and which Regions the configuration watches, with an optional filter
(`eventPattern`).

## Read

- `ListEventRules` with `notificationConfigurationArn` (all pages) → `.eventRules[]`: `source`,
  `eventType`, `regions`, `eventPattern` (JSON string), `statusSummaryByRegion`.
- `GetEventRule` with the rule ARN → the same fields for one rule.
- A missing, empty or `{}` event pattern covers every event of that type (see the
  [event sources](event-sources.md) reference).

## Manage (create, update, delete)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Create: `aws notifications create-event-rule --notification-configuration-arn ARN --source 'aws.ec2'
  --event-type 'EC2 Instance State-change Notification' --regions 'MY_REGION_1' 'MY_REGION_2'
  [--event-pattern '{"detail":{"state":["stopped"]}}'] --region CONTROL_REGION`.
- Update: `aws notifications update-event-rule --arn RULE_ARN [--regions …] [--event-pattern JSON]
  --region CONTROL_REGION`; read the rule first (`get-event-rule --arn RULE_ARN`) and show before → after.
  `--regions` replaces the whole list: the plan shows the full new list (to add a Region: every
  current Region plus the new one, `--regions 'MY_CURRENT_REGION' 'MY_NEW_REGION'`).
- Delete (tier 3): `aws notifications delete-event-rule --arn RULE_ARN --region CONTROL_REGION`.
- Take `source` and the event type only from the [event sources](event-sources.md) reference or the
  console's **Event type** list; never invent one. Pass the API `eventType`, not the console label,
  where they differ (for example **Specific Health events** = `AWS Health Event`). No Regions named: ask which, never guess.
- Up to 10 event rules per configuration, one per source and event type. Deleting the last rule leaves the configuration watching
  nothing; say so in the plan.
