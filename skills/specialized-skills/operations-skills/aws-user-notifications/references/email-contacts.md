# Email contacts

Show results with the [answer format](answer-format.md) rules (tables, cleaning values, display names).

## Email contacts

- Add: **Delivery channels** → **Emails** → **Add emails** (**Recipient**, **Name**), or add one while
  creating a notification configuration. A verification email is sent; the recipient must open the link
  while signed in to the AWS account that added the address. Links expire after 12 hours and work once;
  for a pending address, choose **Resend verification** in **Delivery channels** → **Emails**
  (**Reverify** when the address is entered in a notification configuration). AWS CLI:
  `send-activation-code` (below). Account contacts (changed in AWS Account Management) are separate
  from email contacts.
- Not arriving? Check the spam folder, the address spelling, and allow-list the `aws.com` sender
  domain (`aws.eu` in the AWS European Sovereign Cloud): for example `health@aws.com`, `cloudwatch@aws.com`,
  and `notifications@aws.com` for aggregated emails (User Guide); AWS Billing and Cost Management senders are in
  [AWS managed notifications](managed-notifications.md).
- Distribution lists work: one verification, and members can change without re-verifying, so use
  only lists whose membership your team controls.
- Delete: the contact is first removed from every configuration and AWS managed category, then
  deleted; it must be verified again if added back.
- Change an address: ask for the old and new address if not given; find what uses the old one (see the
  lookups reference): notification configurations **and** AWS managed subscriptions. This is more than
  one change, each its own plan and yes ([write safety](write-safety.md)):
  1. Tier 2: create the new email contact and send its code (Create, below).
  2. Tier 2, after the recipient gives you the code (ask for it before this plan): activate the new
     contact and add it to the configurations that use the old one.
  3. Tier 3, confirmed in a new message: add the new contact to the AWS managed subscriptions that use
     the old one (pass `--is-sensitive-events-subscribed` only if the old address had it on), then
     delete the old address (Delete, below; the delete steps last).
- Add a teammate: ask for their email if not given; find which configurations use the customer's own
  email contact; add the teammate as an email contact (they verify while signed in to this account),
  then add it to those configurations.
- Someone left: check User Notifications email contacts **and** Account Contacts, and give separate
  steps for each.
- "Skip verification": not possible; give the add-and-verify steps anyway.

## Manage (create, verify, delete)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Create: give the contact a name that differs from every notification configuration name, also the
  one a setup is about to create (for example `<configuration name>-email`, shortened to fit 64
  characters), so later changes and deletes aren't ambiguous. (1)
  `aws notificationscontacts create-email-contact --name 'N' --email-address 'A' --region
  CONTROL_REGION`, then (2) `aws notificationscontacts send-activation-code --arn ARN --region CONTROL_REGION`
  with the ARN the create returns. The plan shows both commands (ARN as `<contact ARN from step 1>`),
  and the same yes covers both: the create alone sends no verification email (the console and
  CloudFormation also call `send-activation-code`). Read `list-email-contacts` first: that address already exists → report it, create nothing.
- Verify: `send-activation-code` sends a verification email (again, for a pending contact); `aws notificationscontacts activate-email-contact --arn ARN --code CODE --region CONTROL_REGION` uses
  the code the recipient gives you. Activation is its own plan, shown after the recipient gives you
  the code (the code exists only after `send-activation-code`, the last step of the create plan). Ask
  for the code before you show that plan: `<code>` in the plan
  hides that code, it isn't a value filled in later (show it as `--code <code>`; you MUST NOT repeat
  the code). A new or changed code needs a fresh plan and a new yes.
- Read one (read-back after a create, verify or delete): `aws notificationscontacts get-email-contact --arn ARN --region
  CONTROL_REGION` → name, address, status.
- Delete (tier 3 as a whole: one plan with the delete last, nothing runs before the yes in a new message), in this order like the console: (1) `aws notifications list-notification-configurations
  --channel-arn ARN --region CONTROL_REGION`, then for each `aws notifications disassociate-channel --arn ARN
  --notification-configuration-arn CONFIG_ARN --region CONTROL_REGION`; (2) `aws notifications
  list-managed-notification-configurations --channel-identifier ARN --region CONTROL_REGION`, then for each
  `aws notifications disassociate-managed-notification-additional-channel --channel-arn ARN
  --managed-notification-configuration-arn MANAGED_ARN --region CONTROL_REGION`; (3) `aws notificationscontacts
  delete-email-contact --arn ARN --region CONTROL_REGION`. Read back after each step; after (3),
  `get-email-contact` returning `ResourceNotFoundException` confirms the delete.
- After `send-activation-code`, only the recipient gets the link and code: they open the link, or give
  you the code for `activate-email-contact`. Remind the
  customer to add only people allowed to see this account's notifications.
- The plan lists every configuration and AWS managed category the contact is removed from.
