# Notification events

Show results with the [answer format](answer-format.md) rules (tables, cleaning values, display names).

## Notifications
"List my notifications" (both kinds). Route from the customer's own words: in "list my user
notifications", "user" means **User configured**, not the service name. "List my user notifications": skip step 3 and say AWS managed
notifications aren't included. "List my managed notifications": skip step 2 and say user configured
notifications aren't included. In the **Notification center**, the **AWS managed** tab shows AWS
managed notifications, **User configured** shows notifications from the customer's notification
configurations, and **All** shows both.

Window: the last 7 days by default (`endTime` now, `startTime` 7 × 24 hours earlier; if you don't know
the current time, say the dates you used); a relative time as asked ("last hour", "today" = since 00:00 UTC
or in the customer's timezone if they name one); "latest": a query window of 90 days for user
configured and 3 years for AWS managed notifications. Pass it as `startTime` / `endTime` and report that
window; it's a query window, not a retention period.

1. **Region.** `ListNotificationHubs`, then read the hub the console reads from (SKILL.md). Hubs
   don't backfill, so the oldest hub usually has the longest history; if that call
   fails, try the next hub and say its history may be shorter. With no hubs, skip step 2 and say no
   hub is available to read user configured notifications from.
2. **User configured.** `ListNotificationEvents` in that Region with the window and
   `includeChildEvents` false. Label each row **User configured** and
   name its configuration (match `notificationConfigurationArn` to the configuration name in an
   unfiltered `list-notification-configurations`, all pages). If none has that ARN, show the last part
   of the ARN and say its configuration isn't in the account's current list; say it was deleted only
   if `get-notification-configuration` for that ARN returns `ResourceNotFoundException`. Don't guess a
   name.
3. **AWS managed.** `ListManagedNotificationEvents` in `us-east-1` (`eusc-de-east-1` in the AWS European
   Sovereign Cloud) with the window. Sensitive AWS
   managed notifications (for example billing notices with payment details) are left out by default.
   When the question is about billing or payments, add `--include-sensitive-events`; if that's denied
   (it needs `notifications:AccessSensitiveEvents`) or the AWS CLI doesn't know the option (update the
   AWS CLI), run it without and say sensitive notices weren't included. Label each row **AWS managed**; `ListManagedNotificationConfigurations`
   gives the category name.
4. Put the rows of both kinds in one list and sort it by the top-level `creationTime` of each row
   (both list calls return it; the event times inside `content` come only from the `get-*` calls, so
   don't mix them in), newest first. For "latest", read user configured notifications with the 90-day query window and AWS managed
   ones with the 3-year query window, then compare the newest `creationTime` of each kind as full
   timestamps (year, month, day, then time): line 1 is the later one, whichever kind it is (all rows
   that share that time). Call a row older only if its `creationTime` is earlier.

Columns: Title (the event type) · Type (only when both kinds are listed) · Message (the headline;
for an aggregated row add "(summary of N events)") · Region (console Region name) · Timestamp (UTC).

Say which Region you read. If there are no hubs, say so and that user configured notifications couldn't be read. If the hubs couldn't be read, say that; don't say there are none. Name any Region whose call
failed as not checked. Fetch the children of an aggregated row (`ListNotificationEvents` with
`aggregateNotificationEventArn` and `includeChildEvents` true, or
`ListManagedNotificationChildEvents`) only if asked.

Required line for "list my managed notifications", and nothing after it: "AWS sends these
automatically (for example AWS Health, billing and maintenance notices); by default they go to the account contacts: **Primary** (the root user email address) and the alternate contacts; AWS Marketplace buyer goes to the root user email address only." Console paths only if asked: the **AWS managed** tab in the **Notification center**;
recipients in **AWS managed notifications subscriptions** → **Manage subscriptions**. In the AWS
European Sovereign Cloud, leave out the AWS Marketplace buyer clause: only AWS Health and AWS Billing
and Cost Management notifications are sent there ([lookups](lookups.md), Partitions).

## Commands
Read only. Use the [lookups](lookups.md) commands:

- User configured: `aws notifications list-notification-events --region HUB_REGION --start-time START
  --end-time END --no-include-child-events`, in the hub the console reads from; try the next hub only if that call
  fails.
- AWS managed: `aws notifications list-managed-notification-events --region CONTROL_REGION --start-time START
  --end-time END` (add `--source aws.health` for one service).
- One user configured notification: `aws notifications get-notification-event --arn EVENT_ARN
  --region HUB_REGION`; one AWS managed notification: `aws notifications get-managed-notification-event
  --arn EVENT_ARN --region CONTROL_REGION`; an aggregated AWS managed notification's members: `list-managed-notification-child-events
  --aggregate-managed-notification-event-arn ARN --region CONTROL_REGION`.
- Say which hub Regions you read and which failed.
