# AWS CloudFormation

Use this when the customer manages resources with CloudFormation templates or asks for one. Write the
template from the resource types below. Use the `aws-cloudformation` skill only to validate the
template. Every stack write (`create-change-set`, `execute-change-set`, `create-stack`, `update-stack`,
`delete-stack`) follows the [Deploy](#deploy) section below and [write safety](write-safety.md): deploy
only through a change set, never with `create-stack` or `update-stack` directly, and with literal values
(a fixed change set name, no `$(…)`). In the commercial partition, deploy the stack in `us-east-1` (US East (N. Virginia)); the
resource types aren't available in the other Regions checked. In the AWS European Sovereign Cloud, first confirm each type in
`eusc-de-east-1`, one `aws cloudformation describe-type --type RESOURCE --type-name <resource type>
--region eusc-de-east-1` call per type (`TypeNotFoundException` = not available there). Set the event rule `Regions` to the Regions to watch.

## Resource types

| Resource type | Same as | Required properties | Updatable in place |
|---|---|---|---|
| [`AWS::Notifications::NotificationConfiguration`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-notificationconfiguration.html) | `create-notification-configuration` | `Name`, `Description` | `Name`, `Description`, `AggregationDuration` (`LONG`, `SHORT`, `NONE`) |
| [`AWS::Notifications::EventRule`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-eventrule.html) | `create-event-rule` | `NotificationConfigurationArn`, `Source`, `EventType`, `Regions` | `Regions`, `EventPattern` |
| [`AWS::Notifications::ChannelAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-channelassociation.html) | `associate-channel` | `Arn` (the channel), `NotificationConfigurationArn` | none |
| [`AWS::Notifications::NotificationHub`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-notificationhub.html) | `register-notification-hub` | `Region` | none |
| [`AWS::Notifications::ManagedNotificationAccountContactAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-managednotificationaccountcontactassociation.html) | `associate-managed-notification-account-contact` | `ManagedNotificationConfigurationArn`, `ContactIdentifier` | `IsSensitiveEventsSubscribed` |
| [`AWS::Notifications::ManagedNotificationAdditionalChannelAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-managednotificationadditionalchannelassociation.html) | `associate-managed-notification-additional-channel` | `ManagedNotificationConfigurationArn`, `ChannelArn` | `IsSensitiveEventsSubscribed` |
| [`AWS::Notifications::OrganizationalUnitAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notifications-organizationalunitassociation.html) | `associate-organizational-unit` | `NotificationConfigurationArn`, `OrganizationalUnitId` (`ou-…` or the root `r-…`) | none |
| [`AWS::NotificationsContacts::EmailContact`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-notificationscontacts-emailcontact.html) | `create-email-contact` | `Name`, `EmailAddress` | none |

- `EventType` takes the API value, not the console label (for example `AWS Health Event`, not
  **Specific Health events**); take it from the [event sources](event-sources.md) reference.
- `IsSensitiveEventsSubscribed` is the template form of **Include sensitive events**; the same
  sensitive-data reminder applies before turning it on.

## What forces a replacement
Changing any other property replaces the resource: CloudFormation creates the new one and then
deletes the old one. Check the change set for what is replaced:

- An event rule's `Source`, `EventType` or `NotificationConfigurationArn`: the new rule must reach
  Active before it notifies.
- An email contact's `EmailAddress`: the new contact must be verified again, and configurations
  outside the stack that used the old one lose it.
- A configuration's `Tags` can't change in place: any update that changes `Tags` (alone or with
  `Description` or `AggregationDuration`) fails with AlreadyExists, because the new configuration
  has the same `Name`. An email contact's `Name` or `Tags` change fails the same way unless
  `EmailAddress` also changes. Fix: in the same update, also change the configuration's `Name` (or the
  contact's `EmailAddress`); or remove the resource in one update and add it back in a second (tier 3;
  an email contact must be verified again).
Say which properties force a replacement in the plan.

## What CloudFormation can't do
Use the AWS CLI commands or the console steps for these:

- Turn organization access on or off (`enable-notifications-access-for-organization`).
- Verify an email contact: CloudFormation sends the verification email, and the recipient must open
  it while signed in to the account.
- Change tags in place (see the `Tags` rule above): use `tag-resource` instead and leave the
  template's `Tags` as they are (the stack shows drift; editing the template's `Tags` to match is a
  `Tags` change and hits the rule above).
- Read notifications received.

## Example
A configuration that emails when an EC2 instance stops in a Region you choose (placeholders in `<>`):

```yaml
Resources:
  Ec2StoppedConfig:
    Type: AWS::Notifications::NotificationConfiguration
    Properties:
      Name: ec2-stopped
      Description: Email when an EC2 instance stops
      AggregationDuration: SHORT
  Ec2StoppedRule:
    Type: AWS::Notifications::EventRule
    Properties:
      NotificationConfigurationArn: !GetAtt Ec2StoppedConfig.Arn
      Source: aws.ec2
      EventType: EC2 Instance State-change Notification
      EventPattern: '{"detail":{"state":["stopped"]}}'
      Regions: [<Region to watch>]
  OpsEmail:
    Type: AWS::NotificationsContacts::EmailContact
    Properties:
      Name: ops-team
      EmailAddress: <ops@example.com>
  Ec2StoppedEmail:
    Type: AWS::Notifications::ChannelAssociation
    Properties:
      NotificationConfigurationArn: !GetAtt Ec2StoppedConfig.Arn
      Arn: !GetAtt OpsEmail.Arn
```

The account needs a notification hub first (a `NotificationHub` resource, or an existing hub). If the
hub is in the same template, add `DependsOn: <hub logical ID>` to each
`AWS::Notifications::NotificationConfiguration`, or the configuration can fail before the hub is Active.

## Deploy

- Deploying, updating or deleting a stack changes the account: follow [write safety](write-safety.md).
  The plan is `create-change-set`, then `execute-change-set`; never plan `create-stack` or `update-stack`,
  also when another skill (for example `aws-cloudformation`) offers them. Show the template first. A change set is a preview, not the change: it provisions nothing (a new
  stack waits in `REVIEW_IN_PROGRESS`), so ask before `create-change-set` (tier 2), then show it. The
  change is `execute-change-set`: run it only after a yes to that change set (a change set shows what
  is replaced, so the tier can be worked out before the call). Executing a change set
  that deletes or replaces any of these
  resources, adds an AWS managed notification recipient or an OU, or turns `IsSensitiveEventsSubscribed`
  on, or deleting the stack, is tier 3:
  confirm it in a new message, and nothing runs before that. A change set that removes
  the hub the console reads from is refused (SKILL.md).
- The deploying role needs the same `notifications:` and `notifications-contacts:` actions as the
  matching AWS CLI commands, plus `iam:CreateServiceLinkedRole` for the first hub or configuration ([write safety](write-safety.md), Permissions).
