# Neptune global databases

Contents: [engine upgrades](#engine-upgrades-on-a-global-database) ·
[CloudFormation](#infrastructure-as-code-awsneptuneglobalcluster) ·
[switchover and failover](#switchover-and-failover) ·
[ARC Region switch](#arc-region-switch) · [agent policy](#agent-policy)

A Neptune global database has one read-write primary cluster and up to five
read-only secondary clusters in other Regions, replicated by the storage layer.
Check `aws neptune describe-global-clusters` before any engine, network, or
failover change: membership changes what is supported.

## Engine upgrades on a global database

Some minor engine releases cannot be applied directly to a global database
member, and Neptune's engine-version API does not show it. Before any minor
upgrade of a cluster that might be in a global database:

1. Confirm membership and versions:
   `aws neptune describe-global-clusters --query "GlobalClusters[].{id:GlobalClusterIdentifier,version:EngineVersion,members:GlobalClusterMembers[].DBClusterArn}"`.
   A cluster that is not a member follows the normal minor-upgrade path.
2. List the possible targets:
   `aws neptune describe-db-engine-versions --engine neptune --engine-version <current-engine-version> --query 'DBEngineVersions[0].ValidUpgradeTarget[].[EngineVersion,IsMajorVersionUpgrade]'`.
   A target with `IsMajorVersionUpgrade` true is a major upgrade, which this
   skill does not execute.
3. Read the target's release notes,
   `https://docs.aws.amazon.com/neptune/latest/userguide/engine-releases-<target-engine-version>.html`,
   section "Upgrading global database clusters to this release". If it
   restricts minor upgrades from the member's current version, use the rebuild
   sequence below. Step 2 still lists such targets as valid, with
   `SupportsGlobalDatabases: true`, so it cannot replace this step.

For example, the 1.4.7.0, 1.4.7.1, 1.4.8.0, and 1.4.8.1 release notes all restrict
minor upgrades of global database members running a version earlier than
1.4.7.0, so stepping through 1.4.7.x does not avoid the rebuild. Standalone
clusters and major version upgrades are not affected by these notes.

The release notes prescribe three steps: remove the secondaries, upgrade the
primary, then create new secondaries (steps 2-4 below). Step 1, the lag check
in step 4, and step 5 are recommended additions:

1. Create a manual snapshot of the primary, and record each secondary's
   Region, subnet group, security groups, KMS key, parameter groups, and
   instance classes.
2. Remove each secondary:
   `aws neptune remove-from-global-cluster --region <secondary-region> --global-cluster-identifier <global-id> --db-cluster-identifier <secondary-cluster-arn>`.
   Each removed cluster becomes a standalone read-write cluster, so make sure
   no application writes to it. Cross-Region recovery is unavailable from here
   until step 4 finishes.
3. Upgrade the primary: `aws neptune modify-db-cluster --db-cluster-identifier <primary-id> --engine-version <target-engine-version> --apply-immediately`
   (include custom parameter group names). All instances restart at the same
   time, with 20-30 seconds to several minutes of downtime.
4. Create new secondaries on the same engine version:
   `aws neptune create-db-cluster --region <secondary-region> --db-cluster-identifier <new-secondary-id> --engine neptune --engine-version <target-engine-version> --global-cluster-identifier <global-id> --db-subnet-group-name <name> --vpc-security-group-ids <sg-id> --storage-encrypted --kms-key-id <key-in-that-region>`,
   then `create-db-instance` for each instance. Wait for
   `NeptuneGlobalDBProgressLag` to settle before relying on the secondary.
5. Point readers at the new secondary endpoints. Retire the detached clusters
   through change control; they keep billing until deleted.

Steps 2 and 5 are change-controlled operations. The agent plans them and does
not run them (see [agent policy](#agent-policy)).

## Infrastructure as code: `AWS::Neptune::GlobalCluster`

CloudFormation stacks are Regional: declare the global cluster and primary in
the primary Region's stack, and each secondary `AWS::Neptune::DBCluster` (with
`GlobalClusterIdentifier`) in a stack in its own Region, or use StackSets.

```yaml
Resources:
  GraphGlobalCluster:
    Type: AWS::Neptune::GlobalCluster
    DeletionPolicy: Retain
    UpdateReplacePolicy: Retain
    Properties:
      GlobalClusterIdentifier: social-graph-global
      Engine: neptune
      EngineVersion: <target-engine-version>   # from describe-db-engine-versions
      StorageEncrypted: true
      DeletionProtection: true
      Tags:
        - {Key: created_by, Value: neptune-skill}
        - {Key: generation_model, Value: <model-id>}
  AuditLogGroup:
    Type: AWS::Logs::LogGroup
    DeletionPolicy: Retain
    UpdateReplacePolicy: Retain
    Properties:
      # Neptune writes audit logs to /aws/neptune/<cluster-name>/audit. Creating the
      # group first sets a customer-managed key and a retention period; otherwise
      # Neptune creates it with service-managed encryption and Never Expire
      # retention. The key policy must allow the CloudWatch Logs service.
      LogGroupName: /aws/neptune/social-graph-primary/audit
      KmsKeyId: <log-kms-key-arn>
      RetentionInDays: 365
  PrimaryCluster:
    Type: AWS::Neptune::DBCluster
    DependsOn: AuditLogGroup
    DeletionPolicy: Snapshot
    UpdateReplacePolicy: Snapshot
    Properties:
      DBClusterIdentifier: social-graph-primary
      GlobalClusterIdentifier: !Ref GraphGlobalCluster
      EngineVersion: <target-engine-version>   # from describe-db-engine-versions
      StorageEncrypted: true
      KmsKeyId: <primary-region-key-arn>
      IamAuthEnabled: true
      DeletionProtection: true
      EnableCloudwatchLogsExports: [audit]
      # Audit export needs neptune_enable_audit_log=1 in this parameter group.
      DBClusterParameterGroupName: <cluster-parameter-group>
      DBSubnetGroupName: <subnet-group>
      VpcSecurityGroupIds: [<sg-id>]
      Tags:
        - {Key: created_by, Value: neptune-skill}
        - {Key: generation_model, Value: <model-id>}
```

- To make an **existing** cluster the primary, set `SourceDBClusterIdentifier`
  to its ARN on the global cluster, and omit `Engine`, `EngineVersion`, and
  `StorageEncrypted`; they are inherited from the source.
- Do not add `GlobalClusterIdentifier` to a `DBCluster` that already exists in
  a stack. That property requires replacement. With a custom
  `DBClusterIdentifier`, as in the example, the update fails, because
  CloudFormation cannot replace a custom-named resource unless the name also
  changes; without one, CloudFormation creates a new, empty cluster and deletes
  the old one.
- `GlobalClusterIdentifier`, `SourceDBClusterIdentifier`, `Engine`, and
  `StorageEncrypted` on the global cluster also require replacement. Keep
  `DeletionProtection: true` plus `Retain` policies, and review every change set
  for `Replacement: True` on Neptune resources before executing it.
- `EngineVersion` updates in place (no replacement), but the engine change
  causes an outage, and the minor-upgrade check above still applies.
- CloudFormation cannot delete a global cluster that still has members; detach
  or delete the clusters first.

## Switchover and failover

| Situation | Command | Data loss |
|---|---|---|
| Planned move of the primary; every cluster healthy | `aws neptune switchover-global-cluster --global-cluster-identifier <global-id> --target-db-cluster-identifier <secondary-arn>` | None: secondaries sync first |
| Unplanned outage of the primary Region | `aws neptune failover-global-cluster --global-cluster-identifier <global-id> --target-db-cluster-identifier <secondary-arn> --allow-data-loss` | Up to the replication lag |
| Manual detach-and-promote (rebuild afterwards) | `aws neptune remove-from-global-cluster ...` on the chosen secondary | Up to the replication lag |

- Switchover was previously called managed planned failover. It keeps the
  replication topology; the old primary becomes a secondary.
- `failover-global-cluster` without `--allow-data-loss` performs a switchover.
  Its `--allow-data-loss` and `--switchover` flags are mutually exclusive; for a
  planned move, use `switchover-global-cluster`.
- For an outage, the Neptune user guide documents detach-and-promote, and the
  `FailoverGlobalCluster` API reference says the action is intended for healthy
  global databases. `--allow-data-loss` is the call ARC Region switch makes for
  ungraceful failover. If it fails while the primary Region is impaired, use
  detach-and-promote.
- Choose the secondary with the lowest `NeptuneGlobalDBProgressLag`.
- The promoted cluster does not inherit the primary's complete configuration. Match
  parameter groups, logging, alarms, IAM roles, and S3 or Lambda integrations
  on the target first, then move application writes to its cluster endpoint.
- After detach-and-promote, detach the other secondaries too before rebuilding,
  or writes can split between clusters.

## ARC Region switch

The Amazon Application Recovery Controller (ARC) Region switch "Amazon Neptune
Global Cluster" execution block automates both paths in one plan. Configure
the global database identifier, the cluster ARN for each Region, the option
(**Switchover** or **Failover (data loss)**), and a timeout.

- Graceful execution runs the configured option: `SwitchoverGlobalCluster`
  (no data loss) or `FailoverGlobalCluster` (data loss allowed).
- Ungraceful execution calls `FailoverGlobalCluster` with `AllowDataLoss=true`.
  Use it when the impaired Region cannot be reached, because switchover
  requires a healthy global database. If a switchover is already in progress, Region switch first reverses it,
  then fails over.
- If the target is already the writer, the step completes without changes.
  Otherwise it polls until the target is the writer and `available`, or the
  timeout expires.
- The plan's execution role needs `rds:DescribeGlobalClusters`,
  `rds:DescribeDBClusters`, `rds:FailoverGlobalCluster`, and
  `rds:SwitchoverGlobalCluster`. Narrow `Resource` from the documented sample's
  `"*"` to the global cluster and member clusters where IAM allows it. The
  role also needs the base plan permissions (`iam:SimulatePrincipalPolicy` on
  itself, and `arc-region-switch:GetPlan`, `GetPlanExecution`, and
  `ListPlanExecutions`) and its Region switch trust policy; see the
  `arc-region-switch` skill.
- One plan can run the block against global databases in other accounts. In
  each other account, create a role that trusts only the plan's execution role
  ARN and requires `sts:ExternalId`, and give it the `rds:` permissions above.
  The execution role needs `sts:AssumeRole` on that role. Do not add
  `aws:SourceArn` or `aws:SourceAccount` conditions to this trust policy, even
  where general cross-account guidance (including the `arc-region-switch`
  skill) suggests them: IAM sets those keys only when an AWS service principal
  calls directly, and here the caller is the execution role, so the condition
  never matches and the plan cannot assume the role.
- For plan design, triggers, and execution modes beyond Neptune, use the
  `arc-region-switch` skill.

## Agent policy

The agent never executes `switchover-global-cluster`, `failover-global-cluster`,
`remove-from-global-cluster`, or a Region switch plan execution, even when the
user asks during an incident. Each one moves or splits the writer for every
Region. The agent can: check lag, membership, and versions with read-only
`describe-*` calls and CloudWatch; write the runbook or the Region switch plan
definition; and review a CloudFormation change set. The operator runs the
action through change control, the console, or the Region switch plan.
