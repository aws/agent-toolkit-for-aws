# AWS context reference

Read all of this before planning any collector write. The public [Adding AWS context](https://docs.aws.amazon.com/continuum/latest/userguide/cv-adding-context.html) guide is the source for this contract. All angle-bracket values are placeholders. Keep every prepared file in setup-details' private working directory, as [setup-details](setup-details.md) describes.

## What it adds

A collector gathers AWS context, such as AWS Config resources, AWS Lambda APIs and Amazon EKS context, in the account and Region where it runs. An environment can use that inventory only when all of these hold:

- the environment account has associated the collector with the environment;
- the environment's collector data-access role trusts `continuum.amazonaws.com` for this environment and allows `continuum:GetCollectorDataAccessAuthorization` on the collector;
- for a collector in another account, the collector account's resource policy grants the environment account that action.

The public [quotas page](https://docs.aws.amazon.com/continuum/latest/userguide/quotas.html) allows one collector per account per Region and 100 collectors per environment. The collector and the environment must be in the same Region.

This step is optional. Offer it only after the environment exists, because the role's trust policy names the environment ARN; it works the same for a new or a reused environment. Setup starts no scan after it.

## Choose the accounts

The [deployment profile](deployment-profile.md) says where the code runs. From it, draft the list of AWS accounts and Regions that run this environment's code, show where each entry came from, and ask the developer to confirm or correct the list. If there is no deployment profile, or it does not say where the code runs, ask the developer which accounts and Regions run the code and label each entry as confirmed by the developer. Record each confirmed account ID: the prelude's second-account rule checks each identity against it. Never infer an account from a name, a tag or a profile. Only an account in the environment's Region can contribute; name any entry in another Region and say that this environment cannot use a collector there.

## Identities

Apply the [shared AWS safety prelude](../../../references/aws-safety.md) to every identity. Setup's selected identity is the environment account's identity. For each other account, follow the prelude's [A second account](../../../references/aws-safety.md#a-second-account) rule before any read in that account. Each account's reads and writes use only that account's identity:

| Identity | Reads and writes |
|---|---|
| Collector account | `list-collectors`, `get-collector`, `create-collector`, `get-resource-policy`, `put-resource-policy`, `list-associated-environments`, `aws configservice list-configuration-recorders`, `describe-configuration-recorders --arn` and `describe-configuration-recorder-status --arn`, and `aws iam get-role` for the service-linked roles |
| Environment account | `get-environment`, `list-associated-collectors`, IAM reads and writes for the data-access role, and `associate-collector` |

When the collector is in the environment account, one identity does both, and the cross-account grant below does not apply.

## Discover

All reads, per account, with that account's identity:

1. In each collector account, `aws continuum list-collectors`. A listed collector with status `ACTIVE` is reused: no create write. A collector with status `PENDING_DELETION` blocks this account until its deletion finishes; say so and plan nothing there. No collector means a `create-collector` write. The AWS CLI reference says the list omits a collector that is still being created, so after an ambiguous create, follow [Create the collector](#create-the-collector) before planning another.
2. In each account that needs a collector, `aws iam get-role --role-name AWSServiceRoleForContinuumCollector` and `aws iam get-role --role-name AWSServiceRoleForConfig`; `NoSuchEntity` means the account has none yet. Also run `aws configservice list-configuration-recorders`, which lists customer-managed and service-linked recorders, and keep the response; `describe-configuration-recorders` without `--arn` returns only the customer-managed recorder. For each listed recorder, run `aws configservice describe-configuration-recorders --arn <recorder-arn>` and keep the response. Show the existing recorders by name in the plan.
3. In the environment account, `aws continuum get-environment --environment-id <environment-id>`. Record `environmentArn`, its Region and account, and `configuration.codeConfiguration.collectorDetails.collectorDataAccessRoleArn`, which is absent when no role is stored. List `aws continuum list-associated-collectors --environment-id <environment-id>` with normal CLI auto-pagination, as for `list-code-scans`.
4. If a role is stored, inspect it as setup section 1 inspects a source role: trust, every inline and attached policy version, and the permission boundary. If evaluation is uncertain, say so.

## Create the collector

```bash
aws continuum create-collector --type AWS_COLLECTOR --client-token <token>
```

Use the client-token rule from setup-details' [New integration](setup-details.md#new-integration): one fresh random token per approved create. After an ambiguous response, such as a timeout, resend the same request with the same token; the AWS CLI reference says a retried create with that token returns the original collector rather than creating a duplicate. If the token was lost, run `list-collectors` and wait as below before sending anything. The AWS CLI reference says this creates the collector for the caller's account and provisions an AWS Config service-linked recorder. Do not pass `--kubernetes-cluster-role`; the Amazon EKS step has its own reference.

The create can add two IAM service-linked roles to an account that lacks them: `AWSServiceRoleForContinuumCollector`, which enabling the collector requires (see [Using service-linked roles](https://docs.aws.amazon.com/continuum/latest/userguide/using-service-linked-roles.html)), and AWS Config's `AWSServiceRoleForConfig`, which the new recorder can use. For each role that discovery found absent, the plan says that the create can add it. After the create, read both roles again and record whether each is new.

The [identity-based policy examples](https://docs.aws.amazon.com/continuum/latest/userguide/security_iam_id-based-policy-examples.html) list the caller's permissions: `continuum:CreateCollector`, `continuum:ListCollectors`, `continuum:GetCollector`, `iam:CreateServiceLinkedRole`, `config:DescribeConfigurationRecorders` and `config:PutServiceLinkedConfigurationRecorder`. If the caller's `iam:CreateServiceLinkedRole` grant is limited by `iam:AWSServiceName`, it must allow `collector.continuum.amazonaws.com` and, when the account has no `AWSServiceRoleForConfig`, `config.amazonaws.com`. The recorder reads here also need `config:ListConfigurationRecorders` and `config:DescribeConfigurationRecorderStatus`. Explain a missing grant; do not change the caller's IAM.

In the plan, say that AWS Config can charge for recording configuration items, link [AWS Config pricing](https://aws.amazon.com/config/pricing/), and say the plugin has no cost meter. Name each existing recorder from discovery and say this workflow does not change it.

A collector's status is only `ACTIVE` or `PENDING_DELETION`. If the create response shows `ACTIVE`, no wait is needed. Otherwise wait with a bounded read-only loop until `get-collector --collector-id <collector-id>` returns `ACTIVE`; inside the loop, treat `ResourceNotFoundException` as not yet readable and keep waiting, and stop and report `PENDING_DELETION`. Then, with the collector account's identity, run `get-collector --collector-id <collector-id>` and record `collectorId`, `collectorArn` and `configRecorderArn` from its response, and read:

- `aws configservice describe-configuration-recorders --arn <config-recorder-arn>`: show the new recorder's name, `recordingScope` and `roleARN`. The AWS CLI reference for AWS Config defines `INTERNAL` as recorded for free and `PAID` as affecting your bill.
- `aws configservice describe-configuration-recorder-status --arn <config-recorder-arn>`: show whether it is recording.
- `aws configservice list-configuration-recorders`, and `describe-configuration-recorders --arn <recorder-arn>` for each recorder discovery found. Compare them with the discovery responses as parsed JSON. Show any other change to the recorder list, and stop if an existing recorder changed.

## Data-access role

The environment stores one collector data-access role. `associate-collector` replaces the stored role with the one it is given, and the replacement must also allow every other associated collector. So use one role per environment that allows every collector that contributes to it.

- **No stored role:** create a new role, as the guide describes, with this trust policy:

    ```json
    {"Version":"2012-10-17","Statement":[{"Sid":"AllowContinuumRuntime","Effect":"Allow","Principal":{"Service":"continuum.amazonaws.com"},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":"<environment-account>"},"ArnLike":{"aws:SourceArn":"<environment-arn>"}}}]}
    ```

    `aws iam create-role --role-name ContinuumCollectorDataAccess-<environment-id> --assume-role-policy-document file://<collector-trust.json>`, agreeing a shorter name with the developer if this one exceeds IAM's 64-character limit, then add one inline policy that lists every collector ARN this plan associates:

    ```json
    {"Version":"2012-10-17","Statement":[{"Sid":"AuthorizeCollectorData","Effect":"Allow","Action":"continuum:GetCollectorDataAccessAuthorization","Resource":["<collector-arn>"]}]}
    ```

    `aws iam put-role-policy --role-name ContinuumCollectorDataAccess-<environment-id> --policy-name ContinuumCollectorDataAccess --policy-document file://<collector-access.json>`. A `<collector-arn>` that `create-collector` returns is a placeholder that its response fills.
- **A stored role whose trust allows `continuum.amazonaws.com` with this environment's account and ARN:** reuse it. Never edit its trust or an existing statement. If its policies already allow every collector this plan associates, it needs no IAM write. Otherwise, for each collector the evaluation shows it cannot reach, add only those collector ARNs in a new uniquely named inline policy under setup-details' IAM rule.
- **A stored role whose trust does not fit, or cannot be evaluated:** say so, and offer a new role as above that lists every collector in `list-associated-collectors` plus the new ones. Say that the association will replace the stored role for every associated collector.

Read every role and inline policy back with `get-role` and `get-role-policy`. The caller also needs `continuum:AssociateCollector` on the environment and `iam:PassRole` on the exact role. Explain a missing grant; do not change the caller's IAM.

## Grant another account

Skip this for a collector in the environment account. Otherwise, in the collector account with its identity:

1. `aws continuum get-resource-policy --arn <collector-arn>`. Keep the response unchanged; its `policy` text is the rollback, and `revisionId` guards the write. A collector this plan creates cannot be read at plan time. Plan it against the empty policy `{"Version":"2012-10-17","Statement":[]}`, and show the grant to add with `<collector-arn>` as a placeholder that the create's response fills. After the create, read the policy and use the `revisionId` that read returns; if the policy holds any statement, stop, show it and re-plan.
2. If a statement already allows `arn:aws:iam::<environment-account>:root` the `continuum:GetCollectorDataAccessAuthorization` action on this collector ARN, write nothing. If an explicit Deny applies to that access, stop and report it.
3. Otherwise build the new document: every existing statement unchanged and in order, plus this statement. If the Sid is taken, append the environment account ID to it.

    ```json
    {"Sid":"AllowEnvironmentAccount","Effect":"Allow","Principal":{"AWS":"arn:aws:iam::<environment-account>:root"},"Action":"continuum:GetCollectorDataAccessAuthorization","Resource":"<collector-arn>"}
    ```

    Show the current and new documents in full and point to the added statement.
4. `aws continuum put-resource-policy --arn <collector-arn> --policy file://<collector-policy.json> --expected-revision-id <revision-id>`. The write replaces the whole policy; a policy without the existing statements removes their grants.
5. A `ConflictException` means the policy changed after step 1. Read it again, rebuild the document from the new policy, show it, and wait for approval again. Never send the write without `--expected-revision-id`.
6. Read the policy again and verify that it holds every earlier statement and the new one, and that `revisionId` equals the one the write returned. Compare statements as parsed JSON, not as text.

## Associate

One request per collector, in the environment account. A collector that `list-associated-collectors` already lists needs no request when the stored role's trust fits and its policies allow that collector.

```bash
aws continuum associate-collector --environment-id <environment-id> --collector-arn <collector-arn> --collector-data-access-role-arn <role-arn> --client-token <token>
```

Use the same client-token rule as `create-collector`. The CLI reference says the environment keeps its other associations and that repeating an existing association does not create a duplicate. Verify that the response holds the expected `environmentId` and `environmentArn` and that `associatedCollector` holds the requested `collectorArn` and its `collectorId`. Then list `list-associated-collectors` again and verify each collector ARN, and verify that `get-environment` shows the role as `collectorDataAccessRoleArn`. With each collector account's identity, `aws continuum list-associated-environments --collector-id <collector-id>`, with normal CLI auto-pagination, must list the environment's `environmentArn`.

If the request returns `AccessDeniedException` straight after a new role, inline policy or resource-policy grant, IAM may still be propagating: retry under the execution contract's [write-retry rule](../SKILL.md#execution-contract). Otherwise check the guide's troubleshooting list: the caller's permissions, the role's trust and permission, the resource-policy grant, the same Region, the collector ARN, and any explicit Deny, permission boundary or service control policy.

## Plan

Group the writes by the identity that signs them and by phase. Each group is its own write set under the setup skill's safety-contract item 5, with its own signer check and approval, in this order:

1. collector phase, one write set per collector account: `create-collector`, then `put-resource-policy` for a collector in another account;
2. environment phase, one write set signed by the environment account: the data-access role and its inline policy, then each `associate-collector`.

An identity that signs writes in both phases gets one write set per phase. For example, with environment account A and collector account B, the order is: A creates its collector; B creates its collector and grants A; A creates the role and its policy and associates both collectors. The environment phase's policy and requests use collector ARNs that the collector phase's responses fill.

Plan no write for what is already in place: an `ACTIVE` collector, a resource-policy grant that already allows the environment account, a stored role whose trust fits and whose policies already allow every collector, and an association that `list-associated-collectors` already shows under that role. When everything is in place, the plan has no writes; say so and run the verification reads.

Safety-contract item 9's patch-delivery sentence belongs to the section 3 setup plan; this plan does not repeat it.

Show every undo from setup-details' [rollback table](setup-details.md#rollback) in reverse order, with the identity that would sign it. The guide's revocation paths are the association, the role permission and the cross-account grant; each can be removed on its own.

After the last write, report each collector's ID, ARN, status, recorder ARN, `recordingScope` and recording status, each service-linked role the create added, the role and its policies, the associations, and any resource-policy revision. Say that setup started no scan.
