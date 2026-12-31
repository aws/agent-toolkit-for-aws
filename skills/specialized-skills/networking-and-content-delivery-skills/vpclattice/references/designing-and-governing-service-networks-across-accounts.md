# Designing and Governing Amazon VPC Lattice Service Networks Across Accounts

## Overview

Domain expertise for deciding how many Amazon VPC Lattice service networks an organization needs,
what each one contains, who owns it, and how it is shared — so that application teams publish and
consume services without the platform team becoming a bottleneck or losing control. The workflow
sizes service networks around business domains, applies the single-association model, chooses
between centralized and distributed ownership, and designs the AWS Resource Access Manager (RAM)
sharing that implements it.

The deliverable is the service network layout, the ownership and sharing model with who performs
each step from which account, and IaC resource requirements the customer applies through their own
workflow. Publishing individual services and resources, securing them, and connecting external
networks are separate workflows this design feeds.

Follow the [shared execution model and Regional scope rules](../SKILL.md). This workflow performs
no writes; its AWS calls are read-only discovery and verification.

## Table of Contents

- Overview
- Roles and what each one controls
- Sizing service networks
- The single-association model
- Centralized or distributed ownership
- Sharing with AWS RAM
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## Roles and what each one controls

The service network is the unit of association, sharing, auth policy, access logging, and failure
domain. Three roles act on it, and the design must say which account plays which:

| Role | Creates and controls | Typical owner |
| --- | --- | --- |
| Service network owner | The service network; VPC associations; the network-level auth policy and access logs; who may associate (through RAM) | Central networking or platform account |
| Service owner | Services, listeners, target groups; the service-level auth policy; associating the service with one or more service networks it can reach | Application team account |
| Resource owner | Resource gateways and resource configurations; associating them with service networks | Database or platform team account |

A service or resource configuration can be associated with several service networks, in the
owner's account or shared into others. That is the mechanism for serving several consumer groups
without duplicating the service.

**Constraints:**

- You MUST state, for every association in the design, which role in which account creates it;
  cross-account designs fail on "who runs this step" more than on any technical limit.
- You MUST keep the network-level auth policy with the service network owner and the
  service-level policy with the service owner; collapsing them into one account removes the
  coarse-versus-fine control the model provides.

## Sizing service networks

Size around business domains, not around environments, consumers, or applications:

| Layout | Consequence | Verdict |
| --- | --- | --- |
| One organization-wide service network | One auth policy, one access log, one failure domain, blurred ownership across every service | Anti-pattern |
| One service network per consumer VPC or per application | Inverts the association model; a consumer that needs two providers cannot associate with both directly | Anti-pattern |
| One service network per business domain (payments, identity, data platform), with services published into several networks where several domains consume them | Ownership, policy, and logs align with the team that answers for them; consumers associate once | Recommended |

Service quotas shape the layout — service networks per Region, services, VPC associations, and
resource configurations per service network, and security groups per association — and most are
adjustable. Read the current values from the
[VPC Lattice quotas page](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html) or the
Service Quotas console at design time rather than from memory.

**Constraints:**

- You MUST size around business domains and use multi-network association of a service instead
  of duplicating the service.
- You MUST check the layout against the quotas that matter to it and state which increases the
  customer must request before deployment.
- You SHOULD keep environments (production, development) apart with separate service networks or
  separate accounts, not with auth policy alone.

## The single-association model

A consumer VPC can hold exactly one direct service network association. Everything that VPC's
clients can reach through VPC Lattice is therefore decided by that one choice, which makes the
layout the consumer-visibility contract:

- Clients see every service and resource in the associated network, subject to auth policies and
  security groups.
- A second service network is reachable only through a service network VPC endpoint, which
  scatters security groups, DNS, and auth reasoning across constructs (hybrid workflow).

**Constraints:**

- You MUST treat the single association as the default and the layout as the contract for what
  each consumer VPC sees; do not plan endpoints to "add" networks to a VPC as a routine pattern.
- You MUST tell the customer that the association carries a bounded set of security groups (see the
  quotas page), which are the network-level gate for that VPC's clients, and design them with the
  layout.

## Centralized or distributed ownership

| Model | Who owns the service network | Who associates what | Fits when |
| --- | --- | --- | --- |
| Centralized | A networking account; shared to provider and consumer accounts | Providers share services and resource configurations with the networking account, which associates them with the central network (or providers associate their own with the shared network); consumers associate their VPCs with the shared network | One team governs access and logs for a domain; many small teams consume |
| Distributed | Each consumer account owns its own service network | Providers share services with the consumer account; the consumer associates the shared service and its own VPC | Consumer teams want their own policy and logs; providers publish broadly |

An association must be created by an account that owns one of its two sides: a consumer can't
associate two entities that are both shared with it. In the centralized model, deploy in dependency
order — provider (service or resource configuration, and its share), then service network owner
(find the shared entity with `--resource-owner OTHER-ACCOUNTS`, associate it, share the network),
then consumer (VPC association) — because each step can look up the upstream entity only after its
share exists.

Both are valid and can coexist per domain. The choice changes who pays for what, because charges
attach to different owners for services, resource configurations, and consumer data; read the
current split from [Amazon VPC Lattice pricing](https://aws.amazon.com/vpc/lattice/pricing/) and
state it per model in the design.

It also changes who sees which traffic. A service network's access logs record only traffic from
the VPCs associated with that network, so in the distributed model each consumer's log shows only
its own VPCs; a provider that needs every consumer's traffic subscribes on the service or resource
configuration itself. A service network subscription carries one log type, `SERVICE` or
`RESOURCE`, so a network with both services and resource configurations needs two subscriptions.
Create subscriptions that deliver to the same CloudWatch Logs log group one after another
(`DependsOn` / `depends_on`): each one updates the log group's resource policy, and concurrent
updates fail with `OperationAbortedException`.

**Constraints:**

- You MUST present both models with the who-does-what table and the cost split, and let the
  customer choose per domain.
- You MUST NOT design a model that requires a consumer account to hold IAM rights in the provider
  account; sharing, not cross-account roles, is the mechanism.

## Sharing with AWS RAM

Service networks, services, and resource configurations are all shareable through AWS RAM. Share at
the organizational unit (OU) level so new accounts inherit access without manual onboarding. The
share is a resource in the owner's IaC alongside the service network:

| Component | CloudFormation | Terraform (hashicorp/aws) |
| --- | --- | --- |
| Service network | [`AWS::VpcLattice::ServiceNetwork`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-servicenetwork.html) | [`aws_vpclattice_service_network`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service_network) |
| VPC association (consumer side, with security groups) | [`AWS::VpcLattice::ServiceNetworkVpcAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-servicenetworkvpcassociation.html) | [`aws_vpclattice_service_network_vpc_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service_network_vpc_association) |
| Share to an OU or account | [`AWS::RAM::ResourceShare`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ram-resourceshare.html) | [`aws_ram_resource_share`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_resource_share), [`aws_ram_resource_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_resource_association), [`aws_ram_principal_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_principal_association) |

Cross-account calls reference a shared entity by its ARN (a VPC association's service network
identifier must be an ARN when the accounts differ). One exception:
`AWS::VpcLattice::ServiceNetworkResourceAssociation` accepts `ResourceConfigurationId` only as
`rcfg-…`, so take the ID from the shared ARN.

Shares to accounts inside the organization are accepted automatically when RAM sharing with
AWS Organizations is enabled; otherwise the recipient must accept the invitation before it can
associate anything.

Removing an entity from a share blocks new associations, but existing associations persist until
someone deletes them. Either the entity owner or the account that created the association can
delete it, and the deletion removes it from both accounts.

Resource configurations add one governance switch: the owner can disallow association with
service networks that are shareable, which prevents a consumer from re-sharing the resource
transitively to a third account.

**Constraints:**

- You MUST recommend OU-level shares and name the OU; per-account shares are the manual onboarding
  problem the customer is trying to avoid. Set `allowExternalPrincipals` to false (the default is
  true) when the principals are the organization or its OUs, so the share can't be extended to
  accounts outside the organization.
- You MUST state that a shared service network appears in the consumer account only after the
  share is accepted, and that association and share acceptance are visible only from the account
  that owns them.
- You SHOULD disallow shareable-service-network association on resource configurations whose
  reach must stay bounded to the accounts the owner named.

## Troubleshooting

### A consumer needs services from two domains and cannot associate twice

Expected: one direct association per VPC. Publish the second domain's services into the network
the consumer already has (multi-network association by the service owner), or accept an endpoint
as a documented exception.

### A shared service network does not appear in the consumer account

The RAM share was not accepted, or the principal is a different account or OU than intended.
Verify from the sharing account with `aws ram get-resource-shares --resource-owner SELF` and from
the consumer with `--resource-owner OTHER-ACCOUNTS`.

### Every team wants its own service network

Usually an environments-or-applications layout in disguise. Return to sizing: one network per
business domain, with the team's services published into it, and its own service-level auth policy
for the fine-grained control it actually wants.

### One auth policy change broke unrelated services

The single organization-wide network anti-pattern. Split by domain so a network-level policy
covers only the services whose owner answers for it.

### New accounts keep needing manual onboarding

Shares were made per account. Re-share at the OU level and retire the per-account shares after
verification.

## Procedure

### Overview

This procedure collects the governance requirement, sizes service networks around business
domains, selects the ownership model per domain, designs the RAM sharing, and delivers the layout
with who-does-what and IaC requirements. It performs no writes.

### Parameters

**Required:**

- **domains**: The business domains that publish services and resources, and which teams and
  accounts own each.
- **consumers**: The consumer VPCs and accounts per domain, and which domains each consumer needs.
- **organization**: Whether AWS Organizations and RAM sharing with Organizations are enabled, and
  the OU structure.

**Optional:**

- **existing_networks**: Current service networks, associations, and shares, or read-only access
  to discover them.
- **constraints**: Environments to separate, cost ownership preferences, and teams that must keep
  their own logs or policies.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain organizational terms.
- You MUST offer read-only discovery of existing service networks and shares when the customer
  cannot enumerate them.

### Steps

#### 1. Review the current estate

```bash
aws vpc-lattice list-service-networks --region {region}
aws vpc-lattice list-service-network-vpc-associations --service-network-identifier {service_network_id} --region {region}
aws vpc-lattice list-service-network-service-associations --service-network-identifier {service_network_id} --region {region}
aws ram get-resource-shares --resource-owner SELF --region {region}
```

#### 2. Size the service networks

Apply the sizing table to the domains; map each consumer VPC to exactly one network; list services
that must be published into more than one network. Check quotas.

#### 3. Choose the ownership model per domain

Apply the ownership table; record who creates the network, who shares what to whom, who associates
VPCs, and who pays for what.

#### 4. Design the sharing

Name the OU-level shares for service networks and services, and the resource-configuration
governance switch where reach must stay bounded.

#### 5. Deliver the layout and verification plan

Deliver the layout, the who-does-what matrix, and IaC requirements. Verification, read-only from
each owning account after deployment:

```bash
aws vpc-lattice get-service-network-vpc-association --service-network-vpc-association-identifier {association_id} --region {region}
aws ram list-resources --resource-owner SELF --resource-share-arns {share_arn} --region {region}
```

State that association `ACTIVE` in the network owner's account does not prove the consumer's
share was accepted; that check runs from the consumer account.

### Example

#### Example input

```json
{
  "domains": "payments (account A), identity (account B), data platform (account C, Aurora resources)",
  "consumers": "12 application accounts; all need identity; 5 need payments; 8 need data platform",
  "organization": "Organizations enabled, RAM sharing with Organizations on; OUs: Workloads/Prod, Workloads/Dev",
  "constraints": "separate prod and dev; central team owns logs for payments; app teams want their own logs for identity"
}
```

#### Example output

```text
Layout: three service networks per environment (payments, identity, data-platform), six total,
in a central networking account for payments (centralized: providers share the service in, the
central team owns network policy and logs) and distributed for identity and data platform (each
application account owns a network into which the shared identity service and Aurora resource
configurations are associated). Each application VPC associates once, with the domain network it
needs most; services needed across domains are published into several networks by their owners.
Shares are OU-level to Workloads/Prod and Workloads/Dev; Aurora resource configurations disallow
association with shareable networks so reach stays bounded. Quotas fit defaults. Delivered as IaC
requirements with the who-does-what matrix; the customer applies them through their own workflow.
```

## Security Considerations

- You MUST use ephemeral, least-privilege, read-only credentials; this workflow needs at most
  `vpc-lattice:List*`, `vpc-lattice:Get*`, and `ram:GetResourceShares` / `ram:ListResources`.
- You MUST keep the network-level auth policy and access logs with the service network owner and
  scope every share to the named OU or accounts; a broader share widens who can associate and see
  services.
- You MUST NOT design sharing that lets a consumer re-share a resource transitively when the owner
  needs bounded reach; use the resource configuration's shareable-network restriction.
- You SHOULD enable access logging at the service network level for every domain network,
  delivered to an encrypted destination, and enable AWS CloudTrail for `vpc-lattice` and `ram`
  activity so association and share changes are auditable.

## Additional Resources

- [What is Amazon VPC Lattice? — roles and responsibilities (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/what-is-vpc-lattice.html)
- [Service networks in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-networks.html)
- [Manage the associations for a VPC Lattice service network (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-network-associations.html)
- [Share your services and resources (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/sharing.html)
- [Quotas for Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
- [Sharing your AWS resources with AWS Organizations (AWS RAM User Guide)](https://docs.aws.amazon.com/ram/latest/userguide/getting-started-sharing.html#getting-started-sharing-orgs)
