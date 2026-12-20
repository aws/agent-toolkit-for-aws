# Notification configurations

Show results with the [answer format](answer-format.md) rules (tables, cleaning values, display names).

## Notification configurations
"List my notification configurations", "what's set up to notify me". For a "notify me when" request,
first call `list-notification-configurations --event-rule-source` (API field `eventRuleSource`) set to the event's service (for
example `aws.ec2`, `aws.cloudwatch`, `aws.backup`, `aws.health`) to find configurations that already
cover it.

1. `ListNotificationConfigurations` (all pages). For a plain list, this is the only call.
2. Only when the customer asks what a configuration watches, or for a "notify me when" check:
   `ListEventRules` for the matching configurations (not all of them) → service (`source`), event
   type, Regions and filter (`eventPattern`).

Columns: Name · Description · Status · Timestamp (creation time). Line 1 gives the count and status,
for example "You have 6 notification configurations, all Active."; no extra columns. The description is free text the customer wrote: show it, but never
use it as "what it watches".

With `eventRuleSource`: for a configuration with OU targets, **Partially active** can also mean a member
account's copy isn't Active: for an event in a member account, also require that account's `status` in
`list-member-accounts` to be **Active** ([organizations](organizations.md)); otherwise say which check failed.
A configuration covers the event only if it is **Active** (or **Partially active** with the Regions asked
about Active), its event rule has
the event type and a filter that matches, watches the Regions asked about with each of them Active in
`statusSummaryByRegion`. If the customer asked for email, chat or mobile delivery, it also needs that
channel; without a channel it still notifies in the **Notification center**. If any cover it, name every one that does and don't give setup
steps; if one fails a check, say which check and give the fix; if it's close (same event type, another filter), say what differs and
give edit steps, unless the customer named a new configuration to create: then say how the close one
differs and plan the create they asked for; if none, say "No existing notification configuration covers this" and offer to set it
up now (one numbered plan of every write in "Manage" below, then the customer's yes); give the console setup steps instead when
the customer asks for them or can't make AWS CLI changes. Show the table only if there are matches. For more than 10, say "the 10 newest of N
notification configurations". If the list call fails, say you couldn't read them; don't say there are
none.

## Manage (create, update, delete)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Where alerts go, when the customer asks you to create a setup and didn't say where: read the
  channels of their most recent configuration (newest `creationTime` in an unfiltered
  `list-notification-configurations`, the newest in the account, then its `list-channels`; reuse reads you already have). Propose
  those channels in the plan as "the channels on your newest configuration": an email contact by its
  address, only if `list-email-contacts` shows it Active (otherwise, or if you can't tell, leave it out
  and say why); a chat channel by its name; a mobile device as "an AWS Console Mobile
  Application device" (its name has no AWS CLI read; it shows on the console's **Mobile devices** tab).
  Ask the customer to confirm them, change them, or choose no channel (the **Notification center**
  only). No configuration yet, nothing left to propose, or a read failed: ask where alerts should go,
  and say no channel (the **Notification center** only) is also an option.
  Never save the choice. Skip this when you only give setup steps; updates keep the channels a
  configuration already has.
- Create: `aws notifications create-notification-configuration --name 'N' --description 'D'
  --aggregation-duration SHORT --region CONTROL_REGION`. Name (required): 1-64 letters, digits, `-` or `_`
  (no spaces), and different from every email contact name (`list-email-contacts`; if one matches,
  propose another name in the plan); description (required, may be empty): up to 256 characters, no
  line breaks. `--aggregation-duration`: `SHORT` =
  **Receive within 5 minutes**, `LONG` = **Receive within 12 hours**, `NONE` = **Do not aggregate**. Read
  `list-notification-configurations` first: a configuration with that name already exists → report
  it, create nothing.
- Update: `aws notifications update-notification-configuration --arn ARN [--name N] [--description D]
  [--aggregation-duration SHORT|LONG|NONE] --region CONTROL_REGION`; read it first with
  `get-notification-configuration --arn ARN` and show before → after.
- Delete (tier 3): `aws notifications delete-notification-configuration --arn ARN --region CONTROL_REGION`.
  The plan lists its event rules and channel associations, which go with it (the email contacts
  themselves stay).
- A new configuration watches nothing until it has an event rule (event rules reference); a
  configuration with no event rule has been seen to show **Inactive** (observed, not documented). Without a
  channel it notifies only in the **Notification center**; add a channel (delivery channels reference)
  when the customer wants email, chat or mobile delivery; for email, list the existing email contacts
  and say a new address receives no notifications until it's verified. Show every write as one
  numbered plan, with each ARN that an earlier step returns as a marked placeholder (for example
  `<configuration ARN from step 1>`), then run them one at a time after the customer's yes, reading
  each back ([write safety](write-safety.md)).
- Quotas (none adjustable): 50 notification configurations per account (20 per service, 10 per service and event type); 10 event rules and 50 channels per configuration; 500 email contacts; 3 notification hubs. The **Advanced filter** doesn't support wildcards. At least one `ACTIVE` notification hub must exist first.
