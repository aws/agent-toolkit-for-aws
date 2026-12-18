# Notification hubs

Show results with the [answer format](answer-format.md) rules (tables, cleaning values, display names).

## Notification hubs
"List my notification hubs": `ListNotificationHubs` (all pages). Columns: Region · Status. If there
are none, say "You have no notification hubs" and show no table. If the call fails, say you couldn't
read them; don't say there are none. Required line: "Notification hubs are the Regions (up to three)
where your user configured notifications data is stored and processed in, or replicated to."

- At least one `ACTIVE` hub is needed before any notification configuration can be created; without
  one, the create fails with `ConflictException` ("At least one active notification hub is required").
- Adding a hub starts copying new notifications there; older ones aren't copied (no backfill). A
  removed hub keeps its notifications, but they can't be read until that Region is a hub again.
- In the commercial partition, a configuration's data is stored in US East (N. Virginia) and in each
  Region its event rules watch, so event rules can watch Regions that aren't hubs.

## Manage (register, deregister)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Read `aws notifications list-notification-hubs --region CONTROL_REGION` first.
- Register: `aws notifications register-notification-hub --notification-hub-region REGION --region
  CONTROL_REGION`. Deregister (tier 3): `deregister-notification-hub --notification-hub-region REGION
  --region CONTROL_REGION`.
- Up to 3 hubs. The API rejects deregistering the last `ACTIVE` hub in the account (`ConflictException`,
  "Cannot deregister last ACTIVE notification hub"); an `INACTIVE` hub can be deregistered even when it's the
  only one. This skill also refuses to deregister the hub the console reads from (SKILL.md). In the
  console, choose a Region that the hub Region picker enables; if the customer names one it doesn't
  offer, say so before registering it with the AWS CLI.
- The hub facts above (up to 3 hubs, adding and removing hubs, the last `ACTIVE` hub) are for the
  commercial partition. In the AWS European Sovereign Cloud, EU (Germany) is the only notification hub and
  the User Guide has no page for adding or removing one: don't plan a hub change there
  ([lookups](lookups.md), Partitions).
