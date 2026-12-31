# Connecting Hybrid and External Networks to Amazon VPC Lattice

## Overview

Domain expertise for the scenarios where clients live outside the VPC that is associated with an
Amazon VPC Lattice service network: on-premises data centers over AWS Direct Connect or AWS
Site-to-Site VPN, VPCs whose traffic arrives across VPC peering, AWS Transit Gateway, or AWS Cloud
WAN, a VPC that needs a second service network, and consumers in other Regions. The workflow
explains why a VPC association cannot serve them, maps each scenario to what it requires — the
service network VPC endpoint, its placement, its DNS path, and its cost — and states when deviating
from the single-association model is justified.

The deliverable is the scenario-to-requirement mapping and the design requirements for the
customer's own workflow. The underlying Direct Connect, VPN, Transit Gateway, or Cloud WAN
connectivity belongs to the `directconnect`, `sitetositevpn`, `transitgateway`, and `cloudwan`
skills; this workflow owns the VPC Lattice side.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only calls for
discovery and verification; create endpoints only when the customer explicitly asks for direct
execution after the design is agreed.

## Table of Contents

- Overview
- Why a VPC association does not reach outside the VPC
- The service network VPC endpoint
- Scenario mapping
- Name resolution from outside
- When the exception is justified
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## Why a VPC association does not reach outside the VPC

A VPC association places the VPC Lattice data plane inside that VPC on addresses that belong to
neither VPC: services on link-local `169.254.171.0/24`, resources on `129.224.0.0/17` (IPv6
`fd00:ec2:80::/64` for both). These ranges are not routable beyond the associated VPC. Traffic that
arrives over a peering connection, a Transit Gateway attachment, a Cloud WAN attachment, Direct
Connect, or VPN cannot reach them — nothing errors, the traffic simply never arrives. Windows and
macOS clients inside the VPC even need a static route for the link-local range, which is another
reason to prefer the endpoint for anything but Linux workloads in the associated VPC.

**Constraints:**

- You MUST explain the addressing model before proposing any design; the "extend the network to
  Lattice" plan fails silently and customers rarely diagnose it from symptoms.
- You MUST NOT propose route-table entries, Transit Gateway routes, or peering as a way to reach
  VPC Lattice addresses from another network.

## The service network VPC endpoint

A VPC endpoint of type *service network* (an AWS PrivateLink endpoint) connects one VPC to one
service network and presents every service and resource in it on the VPC's own IP addresses,
which external networks can route to. Properties that shape the design:

| Property | Detail |
| --- | --- |
| Reach | Everything in the service network, from the endpoint VPC and from any network that can route to it |
| Multiplicity | One endpoint per service network; a VPC can hold several endpoints to different networks |
| Addressing | Services: a contiguous block of free IPv4 addresses per Availability Zone, allocated at creation even with no services yet; resources: one address per resource configuration per AZ, spread across elastic network interfaces (ENIs) as they fill; the block sizes are documented in the [PrivateLink guide](https://docs.aws.amazon.com/vpc/latest/privatelink/privatelink-access-service-networks.html) |
| Direction | Connections initiate from the endpoint VPC toward the service network only |
| Sharing | A service network shared through AWS RAM can be reached by an endpoint in the recipient account |
| Security | Security groups on the endpoint; the service network's auth policies and the services' policies still apply |
| Cost | Charged on data processed plus the service network's resource configurations; read the current model from [Amazon VPC Lattice pricing](https://aws.amazon.com/vpc/lattice/pricing/) |

**Constraints:**

- You MUST place the endpoint in at least two Availability Zones with subnets holding the documented
  contiguous free IPv4 block each, and confirm the free space before design; after creation only the
  endpoint's security groups and tags can be changed, so subnets and IP address type are decisions
  for the design, not for later.
- You MUST state that clients entering through an endpoint use the VPC's addresses, so the security
  groups on the VPC association do not apply to them — the endpoint's own security group is their
  network-level gate. Targets still receive traffic from VPC Lattice, so the prefix-list rules on
  target security groups are unchanged.

## Scenario mapping

| Scenario | Where the endpoint lives | What else is required |
| --- | --- | --- |
| On premises over Direct Connect or VPN | In the VPC the hybrid path lands in (or a shared services VPC it can reach) | A resolution path from the data center to the endpoint's DNS names; the hybrid transport itself (other skills) |
| VPCs reaching in over peering or Transit Gateway | In the peered or attached VPC that the others route to, or one endpoint per consumer VPC | Routes to the endpoint VPC already exist by definition; DNS in each consumer VPC |
| VPCs reaching in over Cloud WAN | As above, in a VPC attached to the core network | Segment routing to the endpoint VPC (cloudwan skill) |
| A VPC that already holds its one association and needs a second network | In that VPC | A deliberate exception, documented with its reason |
| Consumers in another Region | In a VPC in the **service network's Region** — the endpoint must be created in the same Region as the service network | IP-level routing between Regions (inter-Region VPC peering, Transit Gateway peering, or Cloud WAN) from the consumer Region to the endpoint VPC, owned by those skills; the consumer's DNS path to the endpoint's names |

**Constraints:**

- You MUST map every external client population to a row and state the non-Lattice prerequisites
  it inherits from the adjacent skill.
- You MUST create the endpoint in the same Region as the service network; there is no cross-Region
  endpoint. Cross-Region consumption is IP routing between Regions to a VPC that holds the endpoint,
  and that routing belongs to the `vpcpeering`, `transitgateway`, or `cloudwan` skill.

## Name resolution from outside

When the endpoint is created, VPC Lattice creates Regional default DNS names for every service and
resource in the network — publicly resolvable names that return the endpoint's private addresses:

```text
{endpoint_id}-{association_id}.{random_hash}.vpc-lattice-svcs.{region}.on.aws   (services)
{endpoint_id}-{association_id}.{rcfg_id}.{random_hash}.vpc-lattice-rsc.{region}.on.aws   (resources)
```

Clients on premises use these names or custom domains. With private DNS enabled on the endpoint,
VPC Lattice creates hosted zones only for resource configurations with custom domain names, and
only when the consumer's DNS chain allows them. A service's custom domain gets no hosted zone
through the endpoint: create your own private hosted zone in the endpoint VPC and alias the custom
domain to the endpoint-specific DNS name for that service (from `describe-vpc-endpoint-associations`).
A VPC association aliases the same custom domain to the service's own DNS name instead, so one URL
works over both connection types with a zone per consumer VPC. The Route 53 Resolver is not
reachable from outside the VPC, so on-premises resolution of private hosted zones needs Route 53
Resolver inbound endpoints and forwarding rules in the data center.

**Constraints:**

- You MUST treat name resolution as a first-class requirement of every external scenario: state
  which names the external clients will use and how they resolve them.
- You MUST apply the resource DNS-preference chain (resources workflow) when external clients
  need custom names for resource configurations; the association-level setting overrides the
  endpoint's.
- You MUST confirm the endpoint VPC has DNS resolution and DNS hostnames enabled.

## When the exception is justified

The single-association model is the default that keeps logs, security groups, and auth reasoning
coherent. Endpoints are the deliberate exception for:

- Clients outside the associated VPC (hybrid, peered, Transit Gateway, Cloud WAN paths).
- A VPC that must reach a second service network.
- Cross-Region consumption.

Each exception changes the picture: security groups move to the endpoint, access logs record the
endpoint VPC as the source, and consumer addressing consumes VPC space.

**Constraints:**

- You MUST record every endpoint with its reason; an endpoint added "to reach more services" is
  the sign of a service network layout that needs the design workflow.
- You MUST state the auth and observability consequences: policies still apply, but `SourceVpc`
  and the log's source fields reflect the endpoint's VPC.

## Troubleshooting

### Works from the associated VPC, fails from on premises or a peered VPC

The client is targeting `169.254.171.x` or `129.224.x.x`. Those are not routable outside the
associated VPC. Use the service network endpoint's DNS names, which resolve to VPC addresses.

### The endpoint exists but on-premises clients cannot resolve the names

The default names are public and resolvable from anywhere; if the client uses a custom domain,
the private hosted zone is only visible to the Route 53 Resolver in the VPC. Add Resolver inbound
endpoints and forward the zone from the data center, or use the default names.

### The endpoint failed to create in a subnet

The subnet lacks the documented contiguous free IPv4 block, or its address type does not match
the endpoint's. Pick a subnet with free contiguous space or a matching type.

### Requests reach the endpoint but return 403

Auth policies still apply through the endpoint, and unsigned requests are anonymous. Route to the
auth workflow; note `SourceVpc` is now the endpoint VPC.

### The endpoint needs different subnets or an IP address type change

Not possible after creation: only security groups and tags are modifiable. Create a new endpoint
with the right subnets and type, move consumers by DNS, then delete the old one.

## Procedure

### Overview

This procedure identifies the external client populations, maps each to its requirements, designs
endpoint placement and name resolution, and delivers the requirements for the customer's workflow.
It creates nothing unless the customer explicitly asks for direct execution.

### Parameters

**Required:**

- **clients**: Where the external clients are — on premises, which VPCs over which path, which
  Regions — and what they must reach.
- **service_network**: The network and whether it is owned or shared into the consumer account.
- **landing_vpc**: The VPC the external path lands in, with subnets per AZ and their free address
  space.

**Optional:**

- **dns**: How the external clients resolve names today (data center resolvers, Route 53 Resolver
  endpoints).
- **exceptions**: VPCs that already hold an association and need a second network.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain networking terms.
- You MUST offer read-only discovery of the landing VPC, its subnets, and existing endpoints when
  the customer cannot enumerate them.

### Steps

#### 1. Review the landing environment

```bash
aws ec2 describe-subnets --filters "Name=vpc-id,Values={landing_vpc_id}" --query 'Subnets[].[SubnetId,AvailabilityZone,AvailableIpAddressCount]' --region {region}
aws ec2 describe-vpc-attribute --vpc-id {landing_vpc_id} --attribute enableDnsSupport --region {region}
aws ec2 describe-vpc-endpoints --filters "Name=vpc-id,Values={landing_vpc_id}" --region {region}
```

#### 2. Map scenarios and design placement and DNS

Apply the scenario table, the endpoint properties, and the name-resolution section. Record each
endpoint with its reason.

#### 3. Deliver the requirements

State the endpoint (VPC, subnets, IP address type, security group, private DNS setting), the DNS
path for each client population, the non-Lattice prerequisites owed to adjacent skills, and the
auth and logging consequences.

**Implementing the design.** Deliver the endpoint through the customer's IaC workflow: a VPC
endpoint of type service network in the landing VPC, with its subnets (one per Availability Zone),
IP address type, security group, and private DNS setting — the subnets and type are immutable after
creation. The service network must already be shared to and accepted by the endpoint's account. The
hybrid transport (Direct Connect, VPN, Transit Gateway, Cloud WAN) and the on-premises resolver path
are the adjacent skills' deliverables.

| Component | CloudFormation | Terraform (hashicorp/aws) |
| --- | --- | --- |
| Service network VPC endpoint | [`AWS::EC2::VPCEndpoint`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ec2-vpcendpoint.html) (type `ServiceNetwork`) | [`aws_vpc_endpoint`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpc_endpoint) |
| Cross-account share of the service network | [`AWS::RAM::ResourceShare`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ram-resourceshare.html) | [`aws_ram_resource_share`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/ram_resource_share) |

Direct execution is the exception: it needs the customer's explicit confirmation, and uses the
[AWS CLI `ec2 create-vpc-endpoint` command](https://docs.aws.amazon.com/cli/latest/reference/ec2/create-vpc-endpoint.html).

#### 4. Provide the verification plan

```bash
aws ec2 describe-vpc-endpoints --vpc-endpoint-ids {endpoint_id} --query 'VpcEndpoints[].State' --region {region}
aws ec2 describe-vpc-endpoint-associations --vpc-endpoint-ids {endpoint_id} --region {region}
```

From the external client, the endpoint's default DNS name for a service resolves to an address in
the landing VPC's CIDR and a request succeeds. The customer can also open the endpoint in the
Amazon VPC console and confirm its state and associations.

### Example

#### Example input

```json
{
  "clients": "on-premises batch hosts over Direct Connect; two VPCs attached to a Transit Gateway; all need the payments service network",
  "service_network": "sn-payments, shared from the networking account",
  "landing_vpc": "shared-services VPC attached to the Transit Gateway, 3 AZs, /24 subnets with >100 free addresses",
  "dns": "data center forwards *.on.aws to Route 53 Resolver inbound endpoints"
}
```

#### Example output

```text
One service network endpoint to sn-payments in the shared-services VPC across three AZs (each
subnet has the contiguous free block the services allocation needs), IPv4, with a security group
allowing HTTPS from the on-premises and spoke CIDRs. On-premises hosts and both spoke VPCs reach
it over their existing Direct Connect and Transit Gateway paths (owned by those skills) using the
endpoint's default DNS names, which resolve to shared-services addresses; the existing Resolver
inbound endpoints already cover custom names. Auth policies still apply; SourceVpc in the log is
the shared-services VPC. Recorded as a justified exception: clients outside any associated VPC.
Delivered as IaC requirements with the verification plan.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials; design and verification need Amazon EC2
  `Describe*` and `vpc-lattice:Get*`; direct execution needs `ec2:CreateVpcEndpoint` on the named
  VPC and service network only.
- You MUST scope the endpoint security group to the external client ranges and listener ports, and
  state that it — not the VPC Lattice prefix lists — is the network-level gate for endpoint traffic.
- You MUST keep auth policies in force through the endpoint and route every external population's
  identity requirements to the auth workflow; the endpoint is connectivity, not authorization.
- You SHOULD keep the hybrid transport encrypted where confidentiality is required (Site-to-Site
  VPN provides IPsec; Direct Connect does not encrypt by default) and enable access logs so
  endpoint-sourced requests are auditable.

## Additional Resources

- [Manage the associations for a VPC Lattice service network (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-network-associations.html)
- [Access service networks through AWS PrivateLink (AWS PrivateLink Guide)](https://docs.aws.amazon.com/vpc/latest/privatelink/privatelink-access-service-networks.html)
- [Control traffic using security groups — managed prefix list (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/security-groups.html)
- [Resolving DNS queries between VPCs and your network (Amazon Route 53 Developer Guide)](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/resolver.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
