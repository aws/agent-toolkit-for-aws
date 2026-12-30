# Sharing VPC Resources Through Amazon VPC Lattice Resource Gateways

## Overview

Domain expertise for giving many consumer VPCs and accounts private, unidirectional TCP access to a
specific resource — an Amazon RDS or Aurora database, an IP address, or a domain name reachable from
the provider VPC, including on-premises and third-party endpoints and centralized interface VPC
endpoints — through an Amazon VPC Lattice resource gateway and resource configuration, without
peering networks together or fronting the resource with a load balancer.

The deliverable is the design — resource gateway sizing and placement, resource configurations,
exposure model, custom domain and DNS-preference chain, sharing requirements — as IaC resource
requirements the customer applies through their own workflow, plus a verification plan. Service
network layout and RAM governance come from the design workflow; HTTP services belong to the
expose workflow; creating the interface VPC endpoints themselves belongs to the `vpcendpoints`
skill — this workflow covers only sharing them.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only calls for
discovery and verification; create resource gateways and configurations only when the customer
explicitly asks for direct execution after the design is agreed.

## Table of Contents

- Overview
- The VPC resources model
- Sizing and placing the resource gateway
- Defining the resource configuration
- Choosing the exposure model
- Custom domain and the private DNS chain
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## The VPC resources model

| Construct | What it does |
| --- | --- |
| Resource gateway | A set of elastic network interfaces (ENIs) in the provider VPC that is the point of ingress; the resource sees traffic arriving from the gateway's local addresses |
| Resource configuration | The logical object consumers are granted access to: a single IP or domain name, a group of children, a child inside a group, or an ARN (Amazon RDS only); attached to one resource gateway |
| Service network resource association | Puts the resource configuration in a service network so every associated consumer VPC can reach it, on an address from `129.224.0.0/17` |
| Resource VPC endpoint | An AWS PrivateLink endpoint that reaches one resource configuration directly from one consumer VPC |

What the model deliberately does not provide, stated up front:

- **Auth policies do not apply.** Access control is the AWS RAM share, security groups on the
  association or endpoint, security groups on the resource gateway, and resource access logs.
- **Access is unidirectional and TCP only.** The consumer connects to the resource; the resource
  never initiates connections back through the gateway. Anything requiring a callback needs a
  different design.
- **Resource connections have an idle timeout** (extendable with TCP keepalives) and no maximum
  lifetime; read the current value from the
  [VPC Lattice quotas page](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html).

**Constraints:**

- You MUST state the three boundaries above before the customer designs controls or flows that
  do not exist in this model.
- You MUST route HTTP-based workloads that need request-level identity control to the expose
  workflow instead.

## Sizing and placing the resource gateway

The gateway's capacity is fixed at creation:

| Setting | Effect | Immutable? |
| --- | --- | --- |
| Subnets (one per Availability Zone) | Where ENIs live; span as many AZs as the resource and consumers use; at least one AZ must overlap with any consumer endpoint | ENIs may be added by VPC Lattice, but plan the AZs up front |
| IP address type (IPv4, IPv6, dual-stack) | Must be compatible with the subnets and the resource's address type; independent of the consumer's address type | Yes |
| IPv4 addresses per ENI | Used for network address translation; each address supports a documented number of concurrent connections per destination IP, so the address count bounds concurrency to one resource — see the [resource gateway documentation](https://docs.aws.amazon.com/vpc-lattice/latest/ug/resource-gateway.html) for the range and per-address capacity | Yes |
| Resource Config DNS Resolution (`PUBLIC` default, or `IN_VPC`) | `IN_VPC` resolves domain-name targets with the provider VPC's DHCP DNS server, required for private DNS servers or names in a Route 53 private hosted zone; `IN_VPC` cannot hold ARN resource configurations and cannot be used with IPv6-only subnets | Yes |

Recreating a gateway to change any of these is a disruptive change for every consumer.

**Constraints:**

- You MUST derive addresses per ENI from expected peak concurrent connections to the busiest
  destination, and AZ coverage from where the resource and consumers live, before anything is
  created.
- You MUST choose `IN_VPC` at creation when any domain-name target resolves only inside the
  provider VPC, and note that a DHCP option set DNS change takes time to propagate to an `IN_VPC`
  gateway (the delay is documented on the resource gateway page).
- You MUST NOT put ARN (Amazon RDS) resource configurations and private domain-name targets on the
  same gateway when `IN_VPC` is required; use two gateways.

## Defining the resource configuration

| Type | Represents | Sharing |
| --- | --- | --- |
| `SINGLE` | One IP address or domain name | Independently |
| `GROUP` | A collection of children, optionally with a group domain | As a unit |
| `CHILD` | One IP or domain inside a group | Only as part of its group |
| `ARN` | A supported AWS resource — Amazon RDS databases only, not publicly accessible | Independently; group-child handled automatically |

Resource definition rules: IPv4 targets must be private addresses in `10.0.0.0/8`,
`100.64.0.0/10`, `172.16.0.0/12`, or `192.168.0.0/16`; a domain-name target whose IP is outside the
VPC needs a NAT gateway in the provider VPC; domain names resolving to public IPv6 are not
supported. Port ranges restrict which ports consumers may connect to; other ports are refused.
Port ranges apply to `SINGLE`, `GROUP`, and `CHILD` (a `CHILD` takes its resource gateway and
protocol from its group); an `ARN` configuration takes neither port ranges nor protocol, they come
from the database.

A `GROUP` needs one service network association for all its children, and a child added later is
reachable by everyone who can reach the group with no new association; `SINGLE` configurations need
one association each. Child custom domains must be subdomains of the group domain, so a name
outside it (for example a dual-stack `*.api.aws` name next to a `<region>.amazonaws.com` group)
needs its own `SINGLE` configuration.

**Constraints:**

- You MUST declare the port ranges the resource accepts on `SINGLE`, `GROUP`, and `CHILD`
  configurations; an undeclared port is not a firewall gap the consumer can route around, it is
  refused. You MUST NOT set port ranges or protocol on an `ARN` configuration.
- You MUST use `GROUP` with a group domain when children need custom subdomains that VPC Lattice
  provisions hosted zones for; without a group domain, child custom domains get no hosted zones.
- You MUST NOT create an ARN resource configuration for a publicly accessible database.

## Choosing the exposure model

| Exposure | Use when | Consequence |
| --- | --- | --- |
| Service network resource association | More than a handful of consumers, or consumers already associated with the service network for services | One association reaches every consumer VPC; charges for associated resource configurations attach to the service network owner (see pricing) |
| Resource VPC endpoint in the consumer VPC | Targeted, limited access from one VPC, or the consumer has no service network | One endpoint per consumer VPC per resource configuration |

Cross-account: share the resource configuration with the consumer account through AWS RAM; the
consumer then associates it with its own service network or creates a resource endpoint. The
owner can disallow association with shareable service networks to prevent transitive re-sharing.
When private DNS is enabled, a resource endpoint and a service network endpoint cannot both exist
for the same resource configuration in one VPC. Database credentials do not travel with the share:
Secrets Manager secrets are not shareable through AWS RAM, so cross-account consumers read them
through a secret resource policy plus their own identity policy, and the secret must be encrypted
with a customer managed KMS key whose key policy allows them (`aws/secretsmanager` cannot be used
cross-account).

The centralized-VPC-endpoints pattern is this model applied to interface VPC endpoints: create them
once in a shared VPC with private DNS enabled, put a resource gateway with `IN_VPC` resolution in
that VPC so it resolves the service names to the endpoint ENIs (with `PUBLIC` they resolve to the
public service addresses), define each endpoint as a domain-name resource configuration whose
target and custom domain are both the service name (`<service>.<region>.amazonaws.com`), and share
them to every consumer instead of duplicating endpoints per VPC. The `ecr.dkr` name embeds the
registry account ID (`<account>.dkr.ecr.<region>.amazonaws.com`). Amazon S3 gateway endpoints serve
only their own VPC and cannot be centralized, so every VPC that pulls ECR images keeps its own.

Modeling the endpoints as children of a `GROUP` with group domain `<region>.amazonaws.com` makes
VPC Lattice answer for that whole domain in each consumer VPC: any AWS service name without a child
returns NXDOMAIN, including the S3 and DynamoDB names that gateway endpoints rely on, unless the
consumer VPC has its own interface endpoint for it (its more specific zone wins). A per-service
group domain (for example `ecr.<region>.amazonaws.com`) narrows that zone; one `SINGLE` per endpoint
leaves every other name resolving as before.

**Constraints:**

- You MUST pick the exposure model from consumer count and service network membership, and state
  who pays for what.
- You MUST tell the customer, before centralizing endpoints as a `GROUP` with a Regional group
  domain, that every AWS service name not in the group stops resolving in consumer VPCs.
- You SHOULD disallow shareable-service-network association when the owner needs reach bounded to
  the accounts named in the share.
- You MUST read the target service network's sharing setting before setting that restriction: a
  service network is shareable unless sharing was disabled when it was created, and a resource
  configuration that disallows shareable service networks cannot be associated with one, so the
  association is rejected.

## Custom domain and the private DNS chain

A resource configuration can carry one custom domain, set at creation and immutable, visible to all
consumers. It decouples the name consumers use from the backing resource so the provider can fail
over or migrate without consumers changing anything.

Whether a consumer VPC actually gets a private hosted zone for that name is decided by a chain with
strict precedence:

1. **Service network resource association** `private-dns-enabled` — overrides everything below. If
   the service network owner associates the resource without private DNS, no consumer gets hosted
   zones for it, whatever they configured.
2. **Consumer preference** on the VPC association, service network endpoint, or resource endpoint:
   `VERIFIED_DOMAINS_ONLY` (default, recommended), `ALL_DOMAINS`,
   `VERIFIED_DOMAINS_AND_SPECIFIED_DOMAINS`, or `SPECIFIED_DOMAINS_ONLY` with a domain list
   (wildcards allowed). The private DNS enabled parameter cannot be changed afterwards.
3. **Domain verification** by the provider unlocks the default preference for consumers. AWS-owned
   names (`*.amazonaws.com`, `*.api.aws`, as used by centralized interface endpoints) cannot be
   verified by the provider, so `VERIFIED_DOMAINS_ONLY` never creates a hosted zone for them.

Exceptions where no hosted zone entry is created: ARN types when the resource gateway is in the
same VPC as the consumer association or endpoint; domain-name targets when the gateway is in the
consumer VPC, resolution is `IN_VPC`, and the custom domain is the same or a parent of the target.
ARN types have private DNS fixed to true.

**Constraints:**

- You MUST design the whole chain explicitly — association setting, consumer preference,
  verification — and verify resolution from a consumer VPC; a missing hosted zone produces no
  error, only a name that never resolves.
- You MUST recommend `VERIFIED_DOMAINS_ONLY` to consumers and domain verification to providers;
  `ALL_DOMAINS` routes every request to that name through VPC Lattice, which is rarely intended.
  For AWS-owned names, consumers instead use `SPECIFIED_DOMAINS_ONLY` (or
  `VERIFIED_DOMAINS_AND_SPECIFIED_DOMAINS`) listing those domains, for example `*.amazonaws.com`.
- You MUST tell the customer the custom domain and private DNS enabled settings are immutable.
- You MUST NOT propose changing the DNS options of an existing service network VPC association:
  `update-service-network-vpc-association` changes only its security groups, so the private DNS
  preference is fixed when the association is created. The recommendation above still applies to
  every new design. Only when a consumer VPC is already associated with a preference that does
  not admit the custom domain (for example the default `VERIFIED_DOMAINS_ONLY` and a name the
  provider has not verified), there are two ways to make the name resolve:
  - Without touching the association: a Route 53 private hosted zone associated with the consumer
    VPC, with a CNAME record for the name pointing at the service network resource association's
    generated DNS name (`dnsEntry.domainName`), which resolves to VPC Lattice addresses. A CNAME
    cannot sit at a zone apex, so the zone is a parent domain of the name, and it then answers
    every name under that domain in the consumer VPC.
  - Recreating the consumer VPC association with a preference that admits the name. Until the new
    association is `ACTIVE`, the VPC loses access to everything in the service network, so this
    needs explicit confirmation even when the request says to proceed.

## Troubleshooting

### Consumers cannot resolve the resource name

Walk the DNS chain in order: the service network resource association has private DNS disabled
(overrides everything); the consumer preference excludes the domain (unverified domain with
`VERIFIED_DOMAINS_ONLY`, always the case for AWS-owned names); or the consumer VPC lacks DNS
resolution and hostnames. Check whether the design hits one of the no-hosted-zone exceptions.

### Connections fail under load while low traffic works

Concurrency exceeded the per-address capacity multiplied by the addresses per ENI toward one
destination, or ports are exhausted while in their reuse cooldown. The address count is immutable:
plan a new gateway with more addresses or spread destinations.

### Connections refused on a port that works from inside the provider VPC

The port is outside the resource configuration's declared port ranges, the resource gateway's
outbound security group does not allow it (including the IPv6 addresses on a dual-stack gateway),
or the resource's security group does not allow inbound from the resource gateway.

### A private hostname resolves for the provider but not through VPC Lattice

The resource gateway uses `PUBLIC` DNS resolution. `IN_VPC` is required and immutable; create a
gateway with `IN_VPC`, and remember ARN configurations cannot share it.

### The consumer designed an auth policy for the database

Auth policies do not apply to resource configurations. Access control is the RAM share, the
security groups on the association or endpoint and on the resource gateway, and resource access
logs.

### A third account can reach the resource

The consumer associated the shared configuration with a service network it then shared onward.
Disallow shareable-service-network association on the resource configuration.

## Procedure

### Overview

This procedure collects the resource requirement, sizes and places the resource gateway, defines
the resource configurations, chooses exposure and the DNS chain, and delivers IaC requirements with
a verification plan. It creates nothing unless the customer explicitly asks for direct execution.

### Parameters

**Required:**

- **resource**: What is shared — RDS or Aurora ARN, IP addresses, or domain names — with the ports
  it accepts and whether the names resolve only privately.
- **consumers**: Consumer VPCs and accounts, their Availability Zones, and whether they already
  associate with a service network.
- **concurrency**: Expected peak concurrent connections to the busiest destination.
- **domain**: The name consumers should use, whether the provider can verify it, and the
  consumers' private DNS preference.

**Optional:**

- **service_network**: The network to associate with (from the design workflow) or a decision to
  use resource endpoints.
- **reach_bounds**: Whether transitive re-sharing must be prevented.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain operational terms, and ask the
  concurrency and DNS-resolution questions explicitly because the answers are immutable.
- You MUST offer read-only discovery of the provider VPC, subnets, DHCP option set, and existing
  gateways when the customer cannot enumerate them.

### Steps

#### 1. Review the provider environment

```bash
aws ec2 describe-subnets --filters "Name=vpc-id,Values={provider_vpc_id}" --region {region}
aws ec2 describe-dhcp-options --dhcp-options-ids {dhcp_options_id} --region {region}
aws vpc-lattice list-resource-gateways --region {region}
aws vpc-lattice list-resource-configurations --region {region}
```

#### 2. Design the gateway, configurations, exposure, and DNS chain

Apply the four design sections. Record every immutable decision (addresses per ENI, IP type, DNS
resolution, custom domain, private DNS enabled) and confirm each with the customer.

#### 3. Deliver IaC requirements

State the resource gateway (VPC, subnets, IP type, addresses per ENI, DNS resolution, security
group with outbound rules to the resource ports, and the resource's inbound rule from that group),
each resource configuration (type, definition, port ranges except for `ARN`, custom domain,
shareable-network restriction), the RAM share, the association or
endpoints with private DNS settings, and the consumer preferences.

**Implementing the design.** Deliver the components below through the customer's IaC workflow in
this order — the resource gateway (with its immutable IP address type, addresses per ENI, and DNS
resolution mode), then each resource configuration attached to it, then the AWS RAM share for
cross-account consumers, then the service network association or the consumer's resource endpoint
with its private DNS setting. The gateway and the custom domain cannot be changed afterwards, so the
design must be confirmed before the first apply.

| Component | CloudFormation | Terraform (hashicorp/aws) |
| --- | --- | --- |
| Resource gateway | [`AWS::VpcLattice::ResourceGateway`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-resourcegateway.html) | [`aws_vpclattice_resource_gateway`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_resource_gateway) |
| Resource configuration (single, group, child, or ARN) | [`AWS::VpcLattice::ResourceConfiguration`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-resourceconfiguration.html) | [`aws_vpclattice_resource_configuration`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_resource_configuration) |
| Cross-account share | [`AWS::RAM::ResourceShare`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ram-resourceshare.html) | [`aws_ram_resource_share`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_resource_share), [`aws_ram_resource_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_resource_association), [`aws_ram_principal_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_principal_association) |
| Service network resource association (private DNS setting) | [`AWS::VpcLattice::ServiceNetworkResourceAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-servicenetworkresourceassociation.html) | [`aws_vpclattice_service_network_resource_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service_network_resource_association) |
| Resource VPC endpoint (consumer side, direct access) | [`AWS::EC2::VPCEndpoint`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-vpcendpoint.html) | [`aws_vpc_endpoint`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpc_endpoint) |

For a `GROUP` with a group domain, check the current [`aws_vpclattice_resource_configuration`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_resource_configuration) and [`awscc_vpclattice_resource_configuration`](https://registry.terraform.io/providers/hashicorp/awscc/latest/docs/resources/vpclattice_resource_configuration) documentation and use the provider whose resource supports the required argument. With `awscc`, its `id` is composite; pass the `rcfg-` part to children and associations. Each `CHILD` sets `resource_configuration_group_id` with no gateway or protocol.

Direct execution is the exception: it needs the customer's explicit confirmation per call, follows
the same order, and uses the [AWS CLI `vpc-lattice` commands](https://docs.aws.amazon.com/cli/latest/reference/vpc-lattice/).

#### 4. Provide the verification plan

Read-only, from the provider and a consumer:

```bash
aws vpc-lattice get-resource-gateway --resource-gateway-identifier {gateway_id} --region {region}
aws vpc-lattice get-service-network-resource-association --service-network-resource-association-identifier {association_id} --region {region}
aws ram get-resource-share-associations --association-type PRINCIPAL --resource-share-arns {share_arn} --region {region}
```

From a client in a consumer VPC, the resource name resolves to a `129.224.x.x` address and a TCP
connection on a declared port succeeds. Share acceptance is visible only from the consumer
account; say so. The customer can confirm the association and DNS settings on the service
network's Resource configuration associations tab in the Amazon VPC console.

### Example

#### Example input

```json
{
  "resource": "Aurora PostgreSQL cluster ARN in the data account, port 5432",
  "consumers": "8 application accounts, 3 AZs each, all associated with the data-platform service network",
  "concurrency": "peak 120,000 connections to the writer",
  "domain": "ledger-db.data.example.internal, provider will verify; consumers keep VERIFIED_DOMAINS_ONLY"
}
```

#### Example output

```text
One resource gateway in the data VPC across three AZs, IPv4, addresses per ENI sized from the
documented per-address capacity to exceed 120,000 with headroom, PUBLIC DNS resolution (ARN type),
outbound security group to the cluster on
5432, and the cluster's security group allowing inbound from it. One ARN resource configuration for
the cluster (port and protocol come from the cluster), custom domain
ledger-db.data.example.internal, shareable-network association disallowed. Shared to the
Workloads OU, associated with the data-platform service network with private DNS enabled; consumers
keep VERIFIED_DOMAINS_ONLY, so the provider's domain verification is a prerequisite. Delivered as
IaC requirements; verify association ACTIVE, the name resolving to 129.224.x.x from a consumer VPC,
and a TCP connect on 5432. Auth policies do not apply; access control is the share, the
association security groups, and resource access logs.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials; design and verification need
  `vpc-lattice:Get*`, `vpc-lattice:List*`, `ram:Get*`, and Amazon EC2 `Describe*`; direct
  execution needs the specific `vpc-lattice:CreateResourceGateway`,
  `vpc-lattice:CreateResourceConfiguration`, `vpc-lattice:CreateServiceNetworkResourceAssociation`,
  and `ram:CreateResourceShare` actions — never wildcards.
- You MUST treat the RAM share as the primary access control and scope it to the named OU or
  accounts; auth policies do not protect resources.
- You MUST scope the resource gateway security group's outbound rules to the resource's addresses
  and ports only (its IPv6 addresses too when the gateway is dual-stack), allow the resource's own
  security group inbound from the resource gateway security group (the resource sees the gateway's
  addresses as the source), and scope the association or endpoint security groups to the consumers
  that need access.
- When the request names the security group the resource gateway must use and tells you to
  proceed without asking, the scoped outbound rule to the resource on that group is part of what
  the request named: add it with the gateway instead of handing it back, because without it the
  gateway never reaches the resource.
- You SHOULD enable resource access logs (`VpcLatticeResourceAccessLogs`) to an encrypted
  destination: a service network access log subscription logs one `serviceNetworkLogType`,
  `SERVICE` or `RESOURCE`, so resource traffic needs a `RESOURCE` subscription on the service
  network or a subscription on the resource configuration itself. Keep TLS between consumer and
  resource where the resource supports it, and recommend `VERIFIED_DOMAINS_ONLY` (the
  specified-domains preferences for AWS-owned names) so consumers only route intended names through
  VPC Lattice.

## Additional Resources

- [VPC resources in Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/vpc-resources.html)
- [Resource gateways (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/resource-gateway.html)
- [Resource configurations for VPC resources (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/resource-configuration.html)
- [Manage the associations for a VPC Lattice service network (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-network-associations.html)
- [Access VPC resources through AWS PrivateLink (AWS PrivateLink Guide)](https://docs.aws.amazon.com/vpc/latest/privatelink/privatelink-access-resources.html)
- [Amazon VPC Lattice resource configurations now support private domain-name targets (AWS What's New)](https://aws.amazon.com/about-aws/whats-new/2026/05/amazon-vpc-lattice/)
- [Access logs (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/monitoring-access-logs.html)
- [Access Secrets Manager secrets from a different account (Secrets Manager User Guide)](https://docs.aws.amazon.com/secretsmanager/latest/userguide/auth-and-access_examples_cross.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
