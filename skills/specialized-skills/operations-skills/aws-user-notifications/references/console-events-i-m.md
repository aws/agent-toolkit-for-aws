# Console event types: aws.i to aws.m

The console's **AWS service name** and **Event type** choices for an event rule, for services whose `eventRuleSource` starts with `aws.i` to `aws.m` (commercial Regions). Event types are listed as the console shows them; a group lists its event types in brackets. Kind: "service events" = the service has its own event types; "CloudTrail only" = only CloudTrail event types (**AWS Console Action via CloudTrail** is a console action that isn't an API call); "edit only" = a removed service: it isn't in the **AWS service name** list when you create a configuration; the console adds removed services to that list when you edit a configuration. **AWS API Call via CloudTrail** isn't offered for any service. No AWS CLI command lists these choices (the `aws notifications` commands only take `--source` and `--event-type`), so this is a 2026-12-08 snapshot of the console lists. Services add and rename event types: when the console shows something else, the console wins.

| Service code (source) | Console service name | Event types (comma separated; a group lists its event types in brackets) | Count | Kind |
|---|---|---|---|---|
| `aws.iam` | IAM | AWS Console Action via CloudTrail, IAM Temporary Delegation Request Created, IAM Temporary Delegation Request Assigned, IAM Temporary Delegation Request Pending Approval, IAM Temporary Delegation Request Rejected, IAM Temporary Delegation Request Accepted, IAM Temporary Delegation Request Finalized, IAM Temporary Delegation Request Expired | 8 | service events |
| `aws.identitystore` | AWS Identity Store | AWS Console Action via CloudTrail, User Created, User Updated, User Deleted, Group Created, Group Updated, Group Deleted, GroupMembership Created, GroupMembership Deleted, IdentityStore Created, IdentityStore Updated, IdentityStore Deleted | 12 | service events |
| `aws.imagebuilder` | Amazon EC2 Image Builder | AWS Console Action via CloudTrail, EC2 Image Builder Image State Change, EC2 Image Builder CVE Detected, EC2 Image Builder Workflow Step Waiting, EC2 Image Builder Image Pipeline Automatically Disabled | 5 | service events |
| `aws.inspector` | Inspector | Inspector Finding, Inspector Scan, Inspector2 Finding, Inspector2 Scan, Inspector2 Coverage, Inspector2 AutoEnable, Inspector2 OnDemand Scan Complete, Inspector2 OnDemand Finding | 8 | service events |
| `aws.inspector-scan` | Inspector SBOM Evaluation | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.inspector2` | Inspector2 | AWS Console Action via CloudTrail, Inspector Finding, Inspector Scan, Inspector2 Finding, Inspector2 Scan, Inspector2 Coverage, Inspector2 AutoEnable, Inspector2 OnDemand Scan Complete, Inspector2 OnDemand Finding | 9 | service events |
| `aws.internetmonitor` | Internet Monitor | AWS Console Action via CloudTrail, Health Event Created, Health Event Updated, Health Event Closed | 4 | service events |
| `aws.iot` | IoT | (not offered when you create a configuration) | 0 | edit only |
| `aws.iotanalytics` | IoT Analytics | (not offered when you create a configuration) | 0 | edit only |
| `aws.iotdeviceadvisor` | AWS IoT Core Device Advisor | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.iotevents` | IoTEvents Input | (not offered when you create a configuration) | 0 | edit only |
| `aws.iotfleethub` | AWS IoT Fleet Hub | (not offered when you create a configuration) | 0 | edit only |
| `aws.iotfleetwise` | AWS IoT FleetWise | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.iotsecuredtunneling` | AWS IoT Secured Tunneling | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.iotsitewise` | AWS IoT SiteWise | AWS Console Action via CloudTrail, Pipeline Execution Running, Pipeline Execution Succeeded, Pipeline Execution Failed, Pipeline Execution Cancelled, Task Execution Submitted, Task Execution Running, Task Execution Succeeded, Task Execution Failed, Enrichment Job Running, Enrichment Job Completed, Enrichment Job Failed | 12 | service events |
| `aws.iottwinmaker` | IoT TwinMaker | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.iotwireless` | AWS IoT Wireless | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.iq` | AWS IQ | (not offered when you create a configuration) | 0 | edit only |
| `aws.ivs` | Interactive Video Service (IVS) | AWS Console Action via CloudTrail, IVS Stream State Change, IVS Stream Health Change, IVS Limit Breach, IVS Recording State Change, IVS Stage Update, IVS Composition State Change, IVS Publisher Recording State Change, IVS Participant Recording State Change, IVS Ad Break State Change, IVS Participant Transcoding State Change | 11 | service events |
| `aws.ivs-test` | Amazon IVS | (not offered when you create a configuration) | 0 | edit only |
| `aws.ivschat` | Amazon Interactive Video Service Chat | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kafka-cluster` | Amazon Managed Streaming for Apache Kafka (MSK) | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kafkaconnect` | Managed Streaming for Kafka Connect | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kendra` | Amazon Kendra | AWS Console Action via CloudTrail, Document State Change | 2 | service events |
| `aws.kendra-ranking` | Kendra Ranking | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kinesis` | Kinesis | (not offered when you create a configuration) | 0 | edit only |
| `aws.kinesisanalytics` | Amazon Managed Service for Apache Flink | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kinesisvideo` | Kinesis video | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.kms` | Key Management Service (KMS) | State Change [KMS Imported Key Material Expiration, KMS CMK Rotation, KMS CMK Deletion], AWS Console Action via CloudTrail | 4 | service events |
| `aws.lakeformation` | Lake Formation | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.lambda` | Lambda | Event Function Version Activating, Event Function Version Activated, Event Function Version Activation Failed, Event Function Version Updating, Event Function Version Updated, Event Function Version Update Failed, Event Function Version Deactivating, Event Function Version Deactivated, Event Function Version Active Non Invocable, Event Function Version Deleting, Event Function Version Deleted | 11 | service events |
| `aws.launchwizard` | AWS Launch Wizard | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.lex` | AWS Lex Bot Alias | (not offered when you create a configuration) | 0 | edit only |
| `aws.license-manager` | AWS License Manager | AWS Console Action via CloudTrail, Grant Change, License Change, License Consumption Change, License Token Change | 5 | service events |
| `aws.license-manager-linux-subscriptions` | AWS License Manager - Linux Subscriptions | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.license-manager-user-subscriptions` | License Manager User Subscriptions | Identity Provider Registered, Identity Provider Registration Failed, Identity Provider Deregistered, Identity Provider Deregistration Failed, License Server Endpoint Healthy, License Server Endpoint Unhealthy, License Server Endpoint Provisioned, License Server Endpoint Provisioning Failed, License Server Endpoint Updated, License Server Endpoint Update Failed, License Server Endpoint Deleted, License Server Endpoint Deletion Failed, User Subscribed, User Subscription Failed, User Unsubscribed, User Unsubscription Failed, User Associated, User Association Failed, User Disassociated, User Disassociation Failed, Instance Activated, Instance Activation Failed, Instance Terminated, Instance Unhealthy | 24 | service events |
| `aws.lightsail` | Amazon Lightsail | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.logs` | CloudWatch Logs | Scheduled Query Completed | 1 | service events |
| `aws.lookoutequipment` | Amazon Lookout for Equipment | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.lookoutvision` | Amazon Lookout for Vision | (not offered when you create a configuration) | 0 | edit only |
| `aws.m2` | AWS Mainframe Modernization | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.machinelearning` | Machine Learning | (not offered when you create a configuration) | 0 | edit only |
| `aws.macie` | Macie | Macie Finding | 1 | service events |
| `aws.macie2` | Amazon Macie | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.managedblockchain` | Managed Blockchain | AWS Console Action via CloudTrail, Managed Blockchain Proposal Status Change, Managed Blockchain Invitation Status Change | 3 | service events |
| `aws.managedblockchain-query` | Managed Blockchain Query | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.managedconnectivity` | managedconnectivity | (not offered when you create a configuration) | 0 | edit only |
| `aws.managedservices` | Managed Services | AWS Console Action via CloudTrail, AMS RFC State Change, AMS Patch Window Execution State Change, EKS Cluster Health State Change, EKS Node Health State Change, EKS Workload Health State Change, EKS Pod Health State Change | 7 | service events |
| `aws.marketplace-commerce-analytics` | AWS Marketplace Commerce Analytics | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.marketplacecatalog` | AWS Marketplace Catalog | AWS Console Action via CloudTrail, Offer Released, Resale Authorization Released, Resale Authorization Restricted, Change Set Succeeded, Change Set Failed, Change Set Cancelled, Products Security Report Created, OfferSet Released, Subsidiary Authorization Created, Subsidiary Authorization Activated, Subsidiary Authorization Updated, Subsidiary Authorization Restricted | 13 | service events |
| `aws.mediaconnect` | MediaConnect | AWS Console Action via CloudTrail, MediaConnect Alert, MediaConnect Source Health, MediaConnect Output Health, MediaConnect Flow Status Change, MediaConnect Flow Maintenance, MediaConnect Flow Health, MediaConnect Output Status Change, MediaConnect Flow Content Quality, MediaConnect Router Input Content Quality, MediaConnect Router Input State, MediaConnect Router Input Route State, MediaConnect Router Input Health, MediaConnect Router Input Failover, MediaConnect Router Input Message, MediaConnect Router Output State, MediaConnect Router Output Route State, MediaConnect Router Output Health, MediaConnect Router Output Message, MediaConnect Flow Source Metadata Changed, MediaConnect Router Input Source Metadata Changed | 21 | service events |
| `aws.mediaconvert` | MediaConvert | AWS Console Action via CloudTrail, MediaConvert Job State Change, Job Engine Version Added, Job Engine Version Updated, Job Engine Version Approaching Expiration | 5 | service events |
| `aws.medialive` | MediaLive | AWS Console Action via CloudTrail, MediaLive Channel State Change, MediaLive Channel Alert, MediaLive Multiplex State Change, MediaLive Multiplex Alert, MediaLive Channel Input Change, MediaLive Input Deletion Failed | 7 | service events |
| `aws.mediapackage` | Elemental MediaPackage | AWS Console Action via CloudTrail, MediaPackage Key Provider Notification, MediaPackage Input Notification, MediaPackage Throttle, MediaPackage HarvestJob Notification | 5 | service events |
| `aws.mediapackagev2` | AWS Elemental MediaPackage V2 | AWS Console Action via CloudTrail, MediaPackageV2 HarvestJob Notification | 2 | service events |
| `aws.mediastore` | MediaStore | AWS Console Action via CloudTrail, MediaStore Object Upload State Change, MediaStore Container State Change, MediaStore Object State Change | 4 | service events |
| `aws.mediatailor` | AWS Elemental MediaTailor | (not offered when you create a configuration) | 0 | edit only |
| `aws.medical-imaging` | HealthImaging | AWS Console Action via CloudTrail, Data Store Creating, Data Store Created, Data Store Creation Failed, Data Store Deleting, Data Store Deleted, Import Job Submitted, Import Job In Progress, Import Job Completed, Import Job Failed, Image Set Created, Image Set Copying, Image Set Copying With Read Only Access, Image Set Copied, Image Set Copy Failed, Image Set Updating, Image Set Updated, Image Set Update Failed, Image Set Deleting, Image Set Deleted | 20 | service events |
| `aws.memorydb` | Amazon MemoryDB | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.meridian-readiness` | AWS Meridian | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.metering-marketplace` | Metering Marketplace | (not offered when you create a configuration) | 0 | edit only |
| `aws.metrics-sagemaker` | SageMaker metrics | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.mgn` | Application Migration Service | AWS Console Action via CloudTrail, MGN Agent Install, MGN Data Replication, MGN Source Server Ready For Test, MGN Data Replication State Change, MGN Source Server Lifecycle State Change, MGN Source Server Launch Result, MGN Source Server Data Replication Stalled Change | 8 | service events |
| `aws.migrationhub` | AWSMigrationHub | (not offered when you create a configuration) | 0 | edit only |
| `aws.migrationhub-orchestrator` | Migration Hub Orchestrator | AWS Console Action via CloudTrail, Migration Hub Orchestrator Resource Status Changed | 2 | service events |
| `aws.migrationhub-strategy` | Migration Hub Strategy Recommendations | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.monitoring` | Monitoring | CloudWatch Alarm State Change, CloudWatch Alarm Configuration Change, CloudWatch Alarm Contributor State Change | 3 | service events |
| `aws.monitron` | Amazon Monitron | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.mturk-requester` | Amazon Mechanical Turk | AWS Console Action via CloudTrail | 1 | CloudTrail only |
| `aws.multi-party-approval` | Multi-party approval | AWS Console Action via CloudTrail | 1 | CloudTrail only |
