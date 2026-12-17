# Troubleshooting

Read this before answering a "not working" question. Run the read operations from the lookups
reference to check each item, and report each result as passed, failed or not checked (say why).

## Notifications aren't arriving
Check in this order (for a configuration with OU targets, also the member account's status in
`list-member-accounts`): the notification configuration is **Active** (or **Partially active** with the
event's Region Active); its event rule's service, event
type, Regions and **Advanced filter** match the event; it has the delivery channel the customer expects (without one, notifications appear only
in the **Notification center**); an email contact is
verified (if not, **Resend verification** in **Delivery channels** → **Emails**); the notification hub isn't inactive. For AWS managed notifications:
the category is turned on and the right **Account Contacts** are on. For email, also suggest checking
spam and allow-listing the aws.com domain (aws.eu in the AWS European Sovereign Cloud; see the email contacts
reference for sender addresses).

## Too many emails
Show each matching configuration's aggregation: **Receive within 5 minutes** or
**Receive within 12 hours** combines events; **Do not aggregate** sends one per event. Then suggest
narrowing the event rule with the **Advanced filter**, or merging configurations that watch the same
event type. Always list the three options (**Receive within 5 minutes**, **Receive within 12 hours**,
**Do not aggregate**) and one line on the **Advanced filter**.

## A chat channel is silent
Check that the configuration is **Active** and the channel is attached to it. For AWS managed
notifications (for billing notices, always name both causes), check that the channel is subscribed to that category in **Manage subscriptions**; for
billing notices, sensitive events reach chat only with **Include sensitive events** on. Beyond that,
the channel is set up in Amazon Q Developer in chat applications.
