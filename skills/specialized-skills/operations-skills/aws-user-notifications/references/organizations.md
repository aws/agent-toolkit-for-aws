# Organization-wide notifications

Organization notification configurations watch events in member accounts and notify the management
account or a delegated administrator.

- Prerequisite: an organization with all features enabled.
- **Trusted access** is enabled from the management account: in the navigation pane, choose
  **Organizations settings**, then **Enable trusted access**. It must be enabled for User
  Notifications even if it's on for other services such as AWS Health.
  (Source note: the User Guide's organization pages say the management account; its AWS Health page
  [managed-notifications-health](https://docs.aws.amazon.com/notifications/latest/userguide/managed-notifications-health.html)
  says "management account or delegated administrator". Follow the organization pages.)
- **Delegated administrators** (up to five) are registered by the management account after trusted
  access is on: **Organizations settings** → **Delegated administrators** →
  **Register administrator**, enter the **AWS account ID**, then **Register**. Each can configure its own
  contacts, channels and organization notification configurations and associate OUs. To let them view
  AWS managed notifications, AWS managed notifications must also be enabled for them. Register only
  accounts your security or operations team controls: they can receive notifications about the member
  accounts in the OUs they associate with.
- Removing a delegated administrator also deletes all of its notification configurations; the console
  asks for written confirmation. Say this before giving the steps.
- **Organization notification configurations** are created by the management account or a delegated
  administrator: create a notification configuration as usual and choose the organization or OUs (not
  individual accounts; use the advanced filter for specific accounts).
- **Member accounts** get read-only copies that never generate notifications in the member account;
  organization notifications go to the account that manages the configuration. Configurations update
  as accounts join or leave.
- Nothing is backfilled from before trusted access was enabled (retention: SKILL.md Facts).
- AWS Health managed notifications can be aggregated across accounts once trusted access is on: the
  management account and delegated administrators get one aggregate notification, and each affected
  member account gets its own.
- Access ENABLED doesn't tell you the account's role (check it with the lookups reference), and
  enabled access isn't the same as having organization configurations: check both.
- Answer for "is this account a delegated administrator / is organization access on?": report the
  role and the access status as two separate facts, then always say (even when a read was denied): trusted access is enabled from
  the management account, in **Organizations settings**; the management account can register up to
  five delegated administrators; and access being on doesn't mean organization notification
  configurations exist.
- Ambiguous "turn on org notifications": ask whether they mean enabling trusted access (management
  account only) or creating an organization configuration.

## Manage (organization access, OUs)
Follow [write safety](write-safety.md): read first, show the plan with the exact commands, wait for the customer's yes, run, read back. Run from the management account (or a delegated administrator for OUs).

- Read the status first: `aws notifications get-notifications-access-for-organization --region CONTROL_REGION`.
- Turn on (tier 3: it widens who sees notifications): `aws notifications enable-notifications-access-for-organization --region CONTROL_REGION`. Turn
  off (tier 3 as a whole: one plan with the disable last, nothing runs before the yes in a new message), in this order like the console: (1) `aws organizations list-delegated-administrators
  --service-principal notifications.amazonaws.com`; (2) for each, `aws organizations
  deregister-delegated-administrator --account-id ID --service-principal notifications.amazonaws.com`;
  (3) `aws notifications disable-notifications-access-for-organization --region CONTROL_REGION`. The plan
  lists what is lost: each delegated administrator (from step 1) and their notification
  configurations, which live in their accounts and can't be listed from here; and the OU targets of
  this account's configurations (`list-notification-configurations`, then
  `list-organizational-units` for each). The console says two things here: its header says
  configurations created for OUs are deleted, and its warning says this account's configurations
  remain but lose their organization settings. Plan for the worse case: list those configurations as
  possibly deleted. If a read fails or a list isn't read to its last page, you MUST stop: don't plan
  the change until what is lost is known. The only allowed gap is each delegated administrator's own
  configurations: name that account in the plan and say its configurations can't be listed here. Read it
  all again right before running, and read back with `list-delegated-administrators` and
  `get-notifications-access-for-organization`.
- OUs on a configuration: read `aws notifications list-organizational-units --notification-configuration-arn
  ARN --region CONTROL_REGION`; add (tier 3: the OU's accounts start generating notifications) with `associate-organizational-unit --organizational-unit-id OU_ID
  --notification-configuration-arn ARN --region CONTROL_REGION`; remove with `disassociate-organizational-unit`
  and the same arguments (tier 2: events from the accounts in that OU stop generating notifications for
  this configuration; adding the OU back undoes it).
- Member accounts that get a configuration: `aws notifications list-member-accounts
  --notification-configuration-arn ARN --region CONTROL_REGION`.
- Show OUs by their name from AWS Organizations, with the OU ID. Show a root ID (`r-…`) as **Root**, like
  the console; `describe-organizational-unit` takes only `ou-…` IDs.
