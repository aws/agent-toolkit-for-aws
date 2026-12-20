# AWS managed notifications

AWS sends these notifications automatically; the customer chooses who receives them. Show results
with the [answer format](answer-format.md) rules.

## Account Contacts (AWS managed notifications)

- Default recipients are in SKILL.md (Facts); the current ones are read with
  `list-managed-notification-channel-associations`. Account contacts are separate from User
  Notifications email contacts.
- Who receives a category is set in **AWS managed notifications subscriptions** →
  **Manage subscriptions** → **Account Contacts**. The contact details themselves (root email,
  alternate contacts) are changed in AWS Account Management.
- For "who receives", say these are AWS managed notifications, then read the recipients of each
  subcategory (`list-managed-notification-channel-associations`) and the alternate contacts the
  category uses, one call per type (for example
  `aws account get-alternate-contact --alternate-contact-type BILLING`), and show each address in full
  next to its label. `ResourceNotFoundException` = that contact isn't set; on AccessDenied name
  `account:GetAlternateContact`. Name **Primary** as the root user email address; this skill doesn't read
  it (it's shown in AWS Account Management).
- A contact in the `list-managed-notification-channel-associations` response receives that
  subcategory. `overrideOption` `DISABLED` = it can't be removed (the console turns off its toggle);
  `ENABLED` or no value = it can be changed.
- End a "who receives" answer with one line on how to change them: **AWS managed notifications
  subscriptions** → **Manage subscriptions** (AWS CLI: the `associate-` / `disassociate-managed-notification-account-contact`
  and `-additional-channel` commands below).

- AWS Health subcategories (as the API and the User Guide name them): Health Operations, Security,
  Billing Notification and Account-Specific Issues; read the current list from
  `list-managed-notification-configurations` before naming them.

## AWS Billing and Cost Management notifications

- AWS Billing and Cost Management subcategories: Billing and Invoices, Payment, Financing, Fraud Prevention, Subscriptions.
- Sensitive events (for example payment or contact details) are excluded by default from additional
  delivery channels, such as chat and mobile push. To include them for a channel (tier 3: it widens who sees them; turning it off is tier 2): `aws
  notifications update-managed-notification-channel-association --managed-notification-configuration-arn
  ARN --channel-identifier CHANNEL --is-sensitive-events-subscribed --region CONTROL_REGION` (or
  `--is-sensitive-events-subscribed` on the associate commands; an older AWS CLI doesn't have them, so
  update the AWS CLI), or in the console: **AWS managed
  notifications subscriptions** → **Manage subscriptions** → **Include sensitive events**. Turn it on only for channels whose members are
  all allowed to see this account's billing and payment details. Viewing them needs `notifications:AccessSensitiveEvents`; subscribing a channel needs
  `notifications:SubscribeSensitiveEvents`. Use this when billing notices reach email but not Slack,
  Microsoft Teams or the AWS Console Mobile Application.
- Emails come from these addresses (not `no-reply@amazonaws.com`); customers with filters or allow-lists
  need to add them:

| Subcategory | Sender address |
|---|---|
| Billing and Invoices | `invoicing@aws.com` |
| Payment | `payment@aws.com` |
| Financing | `financing@aws.com` |
| Fraud Prevention | `fraud-prevention@aws.com` |
| Subscriptions | `billing-subscriptions@aws.com` |

In the AWS European Sovereign Cloud the senders are `invoicing@aws.eu`, `payment@aws.eu`,
`financing@aws.eu`, `fraud-prevention@aws.eu` and `subscriptions@aws.eu`.

## Manage recipients
A "how do I …" question gets one set of steps (the console steps, or the AWS CLI commands when the
customer asks for the CLI) and one line offering to make the change; show a run plan only when the
customer asks you to make the change.
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back.

- Read the recipients first: `aws notifications list-managed-notification-channel-associations
  --managed-notification-configuration-arn ARN --region CONTROL_REGION` (the ARN comes from
  `list-managed-notification-configurations`; take the subcategory by its name).
- Add an account contact (tier 3: it widens who sees them): `aws notifications associate-managed-notification-account-contact
  --contact-identifier ACCOUNT_PRIMARY|ACCOUNT_ALTERNATE_BILLING|ACCOUNT_ALTERNATE_OPERATIONS|ACCOUNT_ALTERNATE_SECURITY
  --managed-notification-configuration-arn ARN --region CONTROL_REGION`.
- Add a channel (tier 3: it widens who sees them): `aws notifications associate-managed-notification-additional-channel --channel-arn
  CHANNEL_ARN --managed-notification-configuration-arn ARN --region CONTROL_REGION`.
- Remove: the matching `disassociate-managed-notification-account-contact` or
  `disassociate-managed-notification-additional-channel` command with the same arguments.
- AWS Health can't be disabled; removing every recipient stops email, chat and mobile push delivery; the notifications stay in the
  **Notification center**.
- Turning a category on or off (**Enable** / **Disable**) has no public API or CLI command: give the
  [console steps](console-steps.md).
