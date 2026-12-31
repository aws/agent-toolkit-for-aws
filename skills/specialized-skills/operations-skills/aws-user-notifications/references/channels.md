# Delivery channels

Delivery channels are where notifications go besides the **Notification center**: email contacts,
chat channels and mobile devices. Show results with the [answer format](answer-format.md) rules.

## Delivery channels
"List my delivery channels" (User Notifications), "who gets my alerts".
**Stop first:** if the customer said "delivery channels" without naming a service (and nothing earlier
in the conversation is about User Notifications), you MUST NOT look
anything up. Ask only "Do you mean AWS User Notifications delivery channels (emails, mobile devices,
chat channels) or AWS Config delivery channels?" and end the turn. Run this once they say User
Notifications. That reply doesn't mean "list my user notifications".
For a list:

1. `aws notificationscontacts list-email-contacts --region CONTROL_REGION` → every email contact, including ones
   not attached to any configuration.
2. Chat channels set up in Amazon Q Developer in chat applications, in `us-east-2` (the Region the
   console reads them from): `aws chatbot describe-slack-channel-configurations --region us-east-2`,
   and `aws chatbot list-microsoft-teams-channel-configurations --region us-east-2` → name
   (`ConfigurationName`), type, and the Slack or Microsoft Teams channel name.
3. Mobile devices have no AWS CLI command: say to check the **Mobile devices** tab on the console's
   **Delivery channels** page.

Outside the commercial partition, first check which channel types it supports, as the
[lookups](lookups.md) Partitions section says: in the AWS European Sovereign Cloud (email only), skip
steps 2 and 3. Step 1 uses `CONTROL_REGION` (SKILL.md).

Which configurations send to each channel is a separate question ("who gets my alerts", "which
configurations use it"): then `ListChannels` for each notification configuration. The ARN's service
gives the type: `notifications-contacts` = email contact, `chatbot` = chat channel, `consoleapp` =
mobile device. For AWS managed notifications, read the categories' recipients
(`ListManagedNotificationChannelAssociations`) only when the customer asks about them; otherwise use
the required line below, which doesn't claim the current recipients. Note configurations with no
channel. Name as recipients only the email contacts and channels attached to a configuration; say
which email contacts aren't attached to any notification configuration (they may still get AWS managed
notifications).

Tables, in this order, skipping empty ones: "Emails" (Name · Endpoint · Verification status; Endpoint
is the console's column name and shows the contact's email address, `address` in the API), "Chat
channels" (Name · Type · Channel). Type is "Slack" or "Microsoft Teams"; Channel is the Slack or
Microsoft Teams channel name. Account
contacts and which configurations use each channel go in your text only.

Answer shape:

- One headline from the counts by type, for example "You have 1 email contact (Active) and no chat
  channels." A chat call that failed: "I couldn't check your Slack channels.", never "none".
- Configurations with no channel: one line saying their notifications appear only in the
  **Notification center**.
- Name every configuration or category whose channels couldn't be read as not checked; don't call it
  "none".
- A notification configuration is not a delivery channel: never count configurations or AWS managed
  categories as channels.

Required line for "who gets my alerts": "AWS managed notifications (AWS Health, AWS Billing and Cost
Management, AWS Marketplace buyer and AWS Partner Central) go to the recipients set in **AWS managed
notifications subscriptions**; by default they go to the account contacts: **Primary** (the root user email address) and the alternate contacts; AWS Marketplace buyer goes to the root user email address only. I didn't read the current recipients."
In the AWS European Sovereign Cloud, name only AWS Health and AWS Billing and Cost Management in this
line and leave out the AWS Marketplace buyer clause ([lookups](lookups.md), Partitions).

## Chat channels (Microsoft Teams, Slack)

- Delivered through Amazon Q Developer in chat applications. Set the channel up there first (a Slack
  workspace or Microsoft Teams administrator may need to approve the Amazon Q Developer app), then pick
  it in User Notifications (**Delivery channels** → **Chat channels**, or **Chat channels** in a
  configuration).
- Removing a channel: check the configuration's other channels first; if it's the only one, the
  configuration will deliver only to the **Notification center**. Ask what to use instead.
- Chat channels can't be deleted from User Notifications, only removed from configurations. AWS
  managed notification subscriptions keep delivering to the channel: turn those off too, on the
  channel's details page.

## Mobile devices (AWS Console Mobile Application)

- "Send my alerts to my phone". Required first line: "There's no AWS CLI command to register a new
  mobile device: set it up with the AWS Console Mobile Application and the AWS User Notifications console."
  Then give the setup steps below. (In the AWS European Sovereign Cloud, say instead that mobile devices
  aren't available there, email only, and stop.) Attach a device
  only by an ARN read from `list-channels` or `list-managed-notification-channel-associations`, never one
  the customer types: the service accepts a made-up device ARN in the caller's own account. Devices
  that aren't on a configuration or an AWS managed category yet can't be listed: the AWS Console
  Mobile Application's device list has no AWS CLI command, and this skill uses only the AWS CLI, so
  point to the console's **Mobile devices** tab.
- Push notifications, not SMS. Install the AWS Console Mobile Application, enable push notifications, and allow
  `consoleapp:ListDeviceIdentities` and `consoleapp:GetDeviceIdentity` so the device appears in User
  Notifications ([IAM permissions for listing mobile devices as delivery channels](https://docs.aws.amazon.com/consolemobileapp/latest/userguide/permissions-policies.html);
  [actions for AWS Management Console Mobile App](https://docs.aws.amazon.com/service-authorization/latest/reference/list_consoleapp.html)).
- Add it under **Delivery channels** → **Mobile devices**, or **Select device** under **AWS Console Mobile Application**
  in a configuration. Devices
  can't be deleted from User Notifications, only removed from configurations; also turn off its AWS
  managed notification subscriptions on the device's details page.

## Not supported
WhatsApp, SMS, pagers and other channels aren't User Notifications delivery channels. Say so and list
the supported ones (email, Microsoft Teams and Slack through Amazon Q Developer in chat applications,
the AWS Console Mobile Application; in the AWS European Sovereign Cloud, email only); don't sketch a
custom integration.

## Manage (add, remove)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Add: `aws notifications associate-channel --arn CHANNEL_ARN --notification-configuration-arn ARN
  --region CONTROL_REGION`. Remove: `disassociate-channel` with the same arguments. Read
  `list-channels --notification-configuration-arn ARN` first: adding a channel that's already there →
  "already there", run nothing; removing a channel that isn't there → "not present", run nothing.
- A new email address must be an email contact first (email contacts reference, verification
  needed). Chat channels are set up in Amazon Q Developer in chat applications first; mobile devices in
  the AWS Console Mobile Application first. A chat channel's ARN is `ChatConfigurationArn` from the `chatbot`
  list calls. A mobile device not attached anywhere has no CLI lookup: give the console steps.
- Removing the only channel leaves notifications in the **Notification center** only; say so.
