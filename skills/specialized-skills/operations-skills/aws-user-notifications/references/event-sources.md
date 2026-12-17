# Event sources: "notify me when …"

The tables below are common examples, not the full or current list: services add and rename event
types. The source of truth is the console's **AWS service name** and **Event type** lists. Quote those labels word for word; when the right event type isn't clear, ask
the customer to pick it there (or check the service's Amazon EventBridge events
documentation); if it isn't listed, say it isn't available instead of guessing.
Rows are ordered by how often customers set them up. Most customers watch every resource and filter
only on state, so default to that and offer narrowing.

For a service or event type that isn't in the tables below, read the console event type catalog for the
first letter after `aws.` in the service code: [a-b](console-events-a-b.md), [c-d](console-events-c-d.md),
[e-h](console-events-e-h.md), [i-m](console-events-i-m.md), [n-r](console-events-n-r.md),
[s-z](console-events-s-z.md) (through `retrieve_skill`: `file="references/console-events-a-b.md"` and so
on). It lists console labels (the API `eventType` can differ, for example **Specific Health events**) for
commercial Regions from a 2026-12-08 snapshot of the console lists (no AWS CLI command lists them): the live console lists win; in the AWS European Sovereign
Cloud some services aren't offered.

## Contents

- [Advanced filter examples](#advanced-filter-examples)
- [Event types](#event-types)
- [Create steps](#create-steps)
- [More event types customers use](#more-event-types-customers-use)
- [Offer a notification](#offer-a-notification)

## Advanced filter examples
Paste these into **Advanced filter (optional)** as written (some are shortened from the linked page). They're the only JSON patterns you may give.
For the other filters in the "Usual filter" column, the customer picks them in the console's state and
filter pickers (or builds and tests a pattern in the Amazon EventBridge console's rule builder). Don't
write other JSON. Wildcards aren't supported.

| Event | Pattern | Source |
|---|---|---|
| EC2 instance stopped | `{"detail": {"state": ["stopped"]}}` (add "stopping", "terminated", "shutting-down" if asked) | [Common event patterns](https://docs.aws.amazon.com/notifications/latest/userguide/common-usecases.html) |
| CloudWatch alarm in ALARM | `{"detail": {"state": {"value": ["ALARM"]}}}` (add "OK" to also hear when it goes back to OK; that includes changes from INSUFFICIENT_DATA, for example right after the alarm is created) | adapted from [Getting started, next steps](https://docs.aws.amazon.com/notifications/latest/userguide/getting-started.html#getting-started-next-steps) |
| One CloudWatch alarm in ALARM | `{"detail": {"alarmName": ["<alarm name>"], "state": {"value": ["ALARM"]}}}` (the exact alarm name; add "OK" to also hear when it goes back to OK; that includes changes from INSUFFICIENT_DATA, for example right after the alarm is created) | built from the `detail.alarmName` and `detail.state.value` fields of the "CloudWatch Alarm State Change" example events in [Alarm events and EventBridge](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch-and-eventbridge.html); [Filtering event rules](https://docs.aws.amazon.com/notifications/latest/userguide/common-usecases.html) shows the same filter by alarm ARN in `resources` |
| AWS Backup job failed | `{"detail": {"state": ["FAILED"]}}` | built from the "Backup Job State Change" example event in [AWS Backup events](https://docs.aws.amazon.com/aws-backup/latest/devguide/eventbridge.html), not a published pattern |
| AWS Health events for EC2 | `{"detail": {"service": ["EC2"]}}` | adapted from [Getting started, next steps](https://docs.aws.amazon.com/notifications/latest/userguide/getting-started.html#getting-started-next-steps) |
| Root user sign-in without MFA | `{"detail": {"userIdentity": {"type": ["Root"]}, "additionalEventData": {"MFAUsed": ["No"]}}}` | adapted from [Getting started, next steps](https://docs.aws.amazon.com/notifications/latest/userguide/getting-started.html#getting-started-next-steps) |
| GuardDuty medium and high severity | `{"detail": {"severity": [{"numeric": [">=", 4]}]}}` | adapted from [Getting started, next steps](https://docs.aws.amazon.com/notifications/latest/userguide/getting-started.html#getting-started-next-steps) |

## Event types

| Customer says | **AWS service name** | **Event type** | Usual filter (in **Advanced filter (optional)**) |
|---|---|---|---|
| "AWS Health events", "scheduled maintenance" | Health | Specific Health events (API `eventType`: `AWS Health Event`) | none, or service + event type category + event type code. Always say AWS Health notices about the account are already AWS managed notifications, on by default (in the **Notification center** and to the account contacts); to only add a channel, add it to the AWS Health category |
| "my CloudWatch alarm(s) fire / clear" | CloudWatch | CloudWatch Alarm State Change | `state.value` (for example ALARM; adding OK also matches changes from INSUFFICIENT_DATA to OK); for one alarm, add its name with the "One CloudWatch alarm in ALARM" pattern above (only when the customer names the alarm) |
| "my EC2 instance(s) stop / start" | EC2 | EC2 Instance State-change Notification | `state` (for example stopped); narrow by instance ID only if asked |
| "abuse reports" | Health | Specific Health Abuse Events (API `eventType`: `AWS Health Abuse Event`) | none |
| "my backup fails" | Backup | Backup Job State Change | `state` (for example FAILED) |
| "GuardDuty finds something" | GuardDuty | GuardDuty Finding | none, or severity through **Advanced filter (optional)** only; don't invent numeric thresholds |
| "someone signs in to the console" | AWS Management Console Sign-in | **Sign-in Events** (stored as "AWS Console Sign In via CloudTrail"). Only for unusual sign-ins: **Sign-in Anomaly Alert** | none, or the root sign-in without MFA pattern above; never offer **AWS Console Action via CloudTrail** for sign-ins (it's console actions) |
| "my billing dashboard report is ready" | AWS Billing and Cost Management Dashboards | Billing and Cost Management Dashboard Schedule Report Created | none |
| "my RDS database fails over / restarts" | Relational Database Service (RDS) | RDS DB Instance Event | no console picker: build and test the pattern in the Amazon EventBridge rule builder, then paste it into **Advanced filter (optional)** (event category, for example failover); for Aurora or Multi-AZ clusters also **RDS DB Cluster Event** (a separate rule) |
| "my backup copy or restore fails" | Backup | Copy Job State Change | `state` (for example FAILED); restores: **Restore Job State Change** (no state picker) |
| "my spend looks unusual" | AWS Cost Explorer | Anomaly Detected | none (anomaly monitors are set up in Cost Anomaly Detection) |
| "my capacity reservation changes" | EC2 | EC2 Capacity Reservation Expired, EC2 Capacity Reservation Failed, EC2 Capacity Reservation Cancelled (and other "EC2 Capacity Reservation …" types) | none |
| "a Private Marketplace request is made" | AWS Marketplace Private Marketplace | Product Request Created | none; also Approved, Declined, Expired and Cancelled |
| "my support case is updated" | Support | Support Case Update | none |
| "a new AWS Artifact report or agreement" | Artifact | AWS Artifact Report Update | none; agreements: **AWS Artifact Agreement Update** |
| "my Step Functions execution fails" | Step Functions | Step Functions Execution Status Change | status (for example FAILED) |
| "my certificate is about to expire" | Certificate Manager | ACM Certificate Approaching Expiration | none. Don't say how many days before expiry the event starts unless an ACM page you read in this conversation says so |
| "Access Analyzer finds something" | Access Analyzer | Access Analyzer Finding | none |
| "a Config rule becomes noncompliant" | Config | Config Rules Compliance Change | message type, rule name, resource type or resource ID |
| "my AMI changes state" | EC2 | EC2 AMI State Change | `State` |
| "my pipeline fails" | CodePipeline | CodePipeline Pipeline Execution State Change | `state` (for example FAILED) |
| "my deployment fails" | CodeDeploy | CodeDeploy Deployment State-change Notification | `state` (for example FAILURE) |
| "my DataSync task or task execution changes state" | DataSync | DataSync Task Execution State Change (a task run); **DataSync Task State Change** (the task itself); also **DataSync Agent State Change**, **DataSync Location State Change** | none, or build and test the pattern in the Amazon EventBridge rule builder; never offer **DataSync Discovery** (removed from the console) |
| "my CloudFormation stack finishes or fails" | CloudFormation | CloudFormation Stack Status Change | no console picker: build and test the pattern in the Amazon EventBridge rule builder, then paste it into **Advanced filter (optional)**; filter on the stack and the complete, failed and rollback statuses. Ask for the stack name if not given |

Not event types (point the customer to the right place):

- "my spend goes over X": budget alerts are set up in AWS Budgets; routine billing notices are AWS managed notifications.
- "my bill / payment": already AWS managed notifications (on by default).
- "someone reads my S3 object": there is no read event type; object reads are CloudTrail data events, off by default and charged. Don't promise it.

## Create steps
Offer to create it for the customer. Read `aws notifications list-notification-hubs --region
CONTROL_REGION` before you plan: a configuration can't be created without an `ACTIVE` hub
([notification hubs](notification-hubs.md)). Then show one numbered plan of every write (a notification
hub if none is `ACTIVE`, in the Region the customer picks, as step 1 (commercial partition only; in the AWS European Sovereign Cloud, say there's no `ACTIVE` hub and stop); an email contact if needed;
configuration; event rule; channel), wait for the customer's yes, then run them one at a time
and read each back (a new hub must read back `ACTIVE` before the configuration step) ([notification configurations](notification-configurations.md),
[event rules](event-rules.md), [write safety](write-safety.md)). Give the create steps in the [console steps](console-steps.md)
reference when the customer asks for console steps or can't make AWS CLI changes. One notification configuration can watch all instances or all alarms (filter on state
only), so check for an existing one before creating another.

## More event types customers use
Grouped by **AWS service name**, in usage order:

- Support Plans: Support Plan Promotion Expiration
- Certificate Manager: ACM Certificate Renewal Action Required, ACM Certificate Rotated, ACM Certificate Expired, ACM Certificate Available, ACM Certificate Revoked
- Trusted Advisor: Trusted Advisor Check Item Refresh Notification
- Relational Database Service (RDS): RDS DB Snapshot Event, RDS DB Security Group Event, RDS DB Parameter Group Event, RDS DB Cluster Snapshot Event, RDS Blue Green Deployment Event, RDS Custom Engine Version Event, RDS DB Proxy Event
- Inspector2: Inspector2 Finding
- Secrets Manager: Secret Label Updated
- Config: Config Configuration Snapshot Delivery Status
- EC2: EBS Volume Notification, EBS Snapshot Notification, EC2 Spot Instance Interruption Warning, EC2 Instance Rebalance Recommendation, Launch Template Alias Change
- Backup: Backup Vault State Change, Backup Plan State Change, Region Setting State Change
- Macie: Macie Finding
- Elastic Container Service (ECS): ECS Task State Change, ECS Deployment State Change, ECS Container Instance State Change
- S3 (Simple Storage Service): Object Created, Object Deleted, Object Restore Completed (only after Amazon EventBridge notifications are turned on for the bucket)
- Amazon OpenSearch Service (managed clusters): Amazon OpenSearch Service Software Update Notification, Amazon OpenSearch Service Notification
- Batch: Batch Job State Change
- EventBridge: Scheduled Event
- Auto Scaling: EC2 Instance Launch Unsuccessful
- CloudWatch: CloudWatch Alarm Configuration Change
- Elastic Disaster Recovery Service: DRS Source Network Protection Status Change
- Amazon EC2 Image Builder: EC2 Image Builder Image State Change, EC2 Image Builder CVE Detected
- Elastic Kubernetes Service (EKS): EKS Addon Health Degraded, EKS Fargate Pod Scheduled Termination
- Control Tower: Drift Detected
- IAM: IAM Temporary Delegation Request Created
- CodeBuild: CodeBuild Build State Change
- WorkSpaces: WorkSpaces Access
- CloudWatch Application Insights: Application Insights Problem Detected

Many services also offer **AWS Console Action via CloudTrail** (actions taken in the console) as an
event type.

## Offer a notification
When the customer deploys, launches, starts, stops or creates something with a clear event worth
hearing about (a stack finished or failed, an instance stopped, an alarm fired, a database failover):

- Answer their question first, completely, with no notification setup inside that answer.
- End with exactly one short line, for example "Want to be told if this instance stops?" Don't give
  the steps unless they say yes.
- Offer at most once per conversation, and not if they declined, if a notification configuration
  already covers that event (check first), or if it's a pure question ("What is CloudFormation?").
- If they say yes: check existing configurations, ask for what's missing (which stack or instance,
  which email address), then show the plan from the create steps above. That yes only means show the
  plan; run nothing until they say yes to the plan.
