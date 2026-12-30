# Choosing Amazon VPC Lattice for Your Application Connectivity

## Overview

Domain expertise for deciding whether a connectivity requirement belongs to Amazon VPC Lattice —
and if so, to services or to VPC resources — or to AWS PrivateLink endpoint services, a load
balancer, or network-level routing with VPC peering, AWS Transit Gateway, or AWS Cloud WAN. The
workflow explains the VPC Lattice model accurately, maps each flow in the requirement to the layer
where it belongs, and returns a recommendation with its rationale, cost drivers, and the follow-on
workflow that designs the chosen approach.

This workflow produces no service network design and performs no writes. Sizing service networks
belongs to the design workflow; publishing a service to the expose workflow; sharing a TCP
resource to the resources workflow.

Follow the [shared execution model and Regional scope rules](../SKILL.md). This workflow's only
AWS calls are optional read-only discovery of the customer's current estate.

## Table of Contents

- Overview
- The VPC Lattice model
- Mapping flows to layers
- Services or VPC resources
- Cost and operational drivers
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## The VPC Lattice model

Explain these constructs before deciding anything; most wrong decisions come from a wrong model.

| Construct | What it is | What it is not |
| --- | --- | --- |
| Service network | The unit of association, sharing, auth policy, access logging, and failure domain. A consumer VPC associates with exactly one service network directly | A VPC, a subnet, or a routing domain |
| Service | An HTTP, HTTPS, gRPC, or TLS-passthrough workload with listeners, rules, and target groups (instances, IP addresses, Lambda functions, an internal ALB) | An Application Load Balancer replacement for client-to-application or internet traffic |
| VPC resource | A resource gateway in the provider VPC plus a resource configuration for a raw-TCP target: an Amazon RDS database, an IP address, or a domain name | A service; auth policies do not apply to it |
| VPC association | Puts the VPC Lattice data plane inside a consumer VPC on addresses that belong to neither VPC (link-local `169.254.171.0/24` for services, AWS-owned non-routable `129.224.0.0/17` for resources) | A route to the provider VPC |
| Service network VPC endpoint | An AWS PrivateLink endpoint that presents the service network on the consumer VPC's own addresses | Needed for clients inside the associated VPC |

Two properties decide most cases:

- **Application layer, independent of topology.** VPC Lattice brokers requests by name over
  addresses that live in neither VPC, so consumer and provider CIDRs never have to be reconciled
  and no routes are exchanged. It works alongside any existing peering, Transit Gateway, or Cloud
  WAN topology, or with none at all.
- **Identity, not network position.** Access is controlled by IAM auth policies and SigV4
  signing (services) or by the AWS RAM share and security groups (resources), with per-request
  access logs, instead of by CIDR allowlists and route tables.

**Constraints:**

- You MUST explain that VPC Lattice and load balancers solve different problems — service-to-
  service across VPCs and accounts versus client-to-application inside a VPC or from the internet
  — and that they compose rather than substitute.
- You MUST NOT present VPC Lattice as requiring, or replacing, peering, Transit Gateway, or Cloud
  WAN; it needs neither and does not carry general IP traffic between whole networks.

## Mapping flows to layers

Collect the requirement in application terms — who calls what, over which protocol, across how
many VPCs and accounts, whether CIDRs overlap or might, and whether access should follow identity
or network position — then assign each flow:

| Flow | Layer | Owning skill or workflow |
| --- | --- | --- |
| Service-to-service HTTP, HTTPS, gRPC, or TLS passthrough across VPCs or accounts | VPC Lattice service | expose workflow |
| Application-to-database or application-to-TCP-endpoint across VPCs or accounts, one direction | VPC Lattice VPC resource | resources workflow |
| AI agent or MCP server calling private tools or data | VPC Lattice service or resource, by who runs the agent | agents workflow |
| Producer publishing one NLB-fronted service to many consumer accounts, where that model already exists | AWS PrivateLink endpoint service | `privatelinkendpointservices` |
| Client-to-application traffic inside one VPC, or from the internet | Application or Network Load Balancer | `applicationloadbalancer`, `networkloadbalancer` |
| Whole networks exchanging IP traffic, bidirectional, any protocol | VPC peering, Transit Gateway, Cloud WAN | `vpcpeering`, `transitgateway`, `cloudwan` |

Signals that point at VPC Lattice specifically: overlapping or unplanned CIDRs, many-to-many
consumption across accounts, a desire to retire load balancers and sidecars, identity-based
access control, and per-request audit logs without building them.

Signals that point away: the provider must initiate connections back to the consumer; the
traffic is not TCP-based at all; the requirement is bidirectional reachability between address
spaces rather than named services; or a single VPC with one client tier and one application tier.

**Constraints:**

- You MUST assign every flow in the requirement individually; one requirement commonly needs two
  layers (for example, Lattice for service calls and Transit Gateway for a shared egress VPC).
- You MUST call out any flow the customer is about to route through the wrong layer, and the cost
  it carries — a peering mesh built "so Lattice can reach the other VPCs" is paid for twice.
- You MUST route flows that need bidirectional reachability or non-TCP protocols away from VPC
  Lattice, stated plainly.

## Services or VPC resources

Once VPC Lattice fits, decide the construct family per flow:

| Choose | When |
| --- | --- |
| Service | The target speaks HTTP, HTTPS, or gRPC, or you want TLS passthrough to an application that terminates TLS itself; you need listener rules, weighted routing, health checks, or auth policies |
| VPC resource | The target is a database or another raw-TCP endpoint reached by ARN, IP address, or domain name; access is unidirectional from consumer to resource; identity control at the request level is not required |

Both families share one service network, so a single design usually contains both.

**Constraints:**

- You MUST NOT force HTTP semantics onto a database, or dismiss VPC Lattice because "the workload
  is TCP"; TCP has a home in VPC resources.
- You MUST state that auth policies do not apply to resource configurations before the customer
  designs identity controls that do not exist there.

## Cost and operational drivers

Carry these into the recommendation so the customer decides with the full picture:

- VPC Lattice pricing has dimensions for services, requests, data, and resource configurations, and
  the charges attach to different owners than the alternatives (load balancers, endpoints, NAT).
  Read the current model from [Amazon VPC Lattice pricing](https://aws.amazon.com/vpc/lattice/pricing/)
  and compare like for like.
- VPC Lattice routes with Availability Zone affinity; check the pricing page for how inter-AZ
  traffic is treated before assuming a saving.
- VPC Lattice is Regional. Cross-Region consumption uses a service network VPC endpoint, which has
  its own cost profile on the same pricing page.
- Nothing to patch or scale: no load balancers, proxies, or sidecars. Operational cost moves to
  governing service networks, shares, and auth policies.

## Troubleshooting

### The customer rejects VPC Lattice because "we already have Transit Gateway"

Different layers. Transit Gateway moves IP traffic between networks; VPC Lattice connects named
services with identity-based access. They coexist, and VPC Lattice does not need the hub to reach
another VPC. Re-run the flow mapping.

### The customer wants VPC Lattice to replace an internet-facing ALB

Out of scope for VPC Lattice: there is no ingress path from outside the VPC. Keep the ALB for
client-to-application traffic and use VPC Lattice for the service-to-service calls behind it, or
register the internal ALB as a VPC Lattice target where both are needed.

### The customer plans a full service mesh for one shared database

That is one VPC resource, not a mesh of services. Route to the resources workflow and keep the
service network small.

### CIDRs overlap and the customer assumes renumbering is required

Not for VPC Lattice: services and resources are reached over addresses in neither VPC. Renumbering
is only required for flows that stay on network-level routing.

### The requirement includes the provider calling the consumer back

Resource access is unidirectional and services are request-response. Design the return path as
its own flow, or route it to network-level connectivity, before recommending VPC Lattice.

## Procedure

### Overview

This procedure collects the connectivity requirement, explains the model, maps every flow to its
layer and construct family, and returns a recommendation with rationale and the follow-on
workflow. It performs no writes.

### Parameters

**Required:**

- **flows**: Each caller-to-callee pair with protocol, direction, and whether it crosses a VPC or
  account boundary.
- **estate**: VPCs and accounts involved, whether CIDRs overlap or are unplanned, and the current
  connectivity (peering, Transit Gateway, Cloud WAN, PrivateLink, load balancers, or none).
- **access_model**: Whether access should follow identity, network position, or both, and whether
  per-request audit logs are required.

**Optional:**

- **constraints**: Compute types in play (EC2, ECS, EKS, Lambda), Regions, existing load balancers
  to keep, and cost sensitivity.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain application terms.
- You MUST offer read-only discovery of the current estate (VPCs, peering, Transit Gateway
  attachments, load balancers, endpoint services) when the customer cannot enumerate it.

### Steps

#### 1. Review the requirement and the estate

Confirm every flow's protocol, direction, and boundary. Optionally verify the current estate
read-only:

```bash
aws ec2 describe-vpcs --region {region}
aws ec2 describe-vpc-peering-connections --region {region}
aws elbv2 describe-load-balancers --region {region}
aws vpc-lattice list-service-networks --region {region}
```

#### 2. Explain the model

Walk the construct table and the two deciding properties. Correct any "ALB replacement" or
"needs Transit Gateway" assumption before mapping.

#### 3. Map flows to layers and construct families

Apply the flow table, then the services-or-resources table. Flag flows routed away from VPC
Lattice and flows the customer was about to place on the wrong layer.

#### 4. Deliver the recommendation

State, per flow, the layer, the construct family, the rationale, the cost and operational drivers,
and the follow-on workflow. Name the adjacent skills for flows that leave VPC Lattice.

### Example

#### Example input

```json
{
  "flows": "orders (ECS) -> inventory (EKS) HTTPS; orders -> Aurora PostgreSQL in the data account; batch (Lambda) -> orders gRPC",
  "estate": "three accounts, five VPCs, two of them 10.0.0.0/16; peering between two; no Transit Gateway",
  "access_model": "identity-based, audit log of every request required",
  "constraints": "keep the existing internal ALB in front of orders for now"
}
```

#### Example output

```text
Recommendation: VPC Lattice, one service network. orders and inventory are VPC Lattice services
(HTTPS and gRPC; the internal ALB registers as an ALB target group for orders so nothing moves
yet). Aurora is a VPC resource shared from the data account through a resource gateway; auth
policies do not apply there, so access is the RAM share plus security groups plus resource logs.
The overlapping 10.0.0.0/16 VPCs need no renumbering. The existing peering carries no Lattice
traffic and can be retired once nothing else uses it. Next workflows: design (service network
layout and sharing), expose (orders, inventory), resources (Aurora), auth (AWS_IAM policies).
```

## Security Considerations

- You MUST use ephemeral, least-privilege, read-only credentials; this workflow needs at most
  Amazon EC2 and Elastic Load Balancing `Describe*` and `vpc-lattice:List*` operations.
- You MUST present identity-based access (auth policies and SigV4 for services; RAM shares and
  security groups for resources) as the reason to choose VPC Lattice for sensitive flows, and
  state where it does not apply.
- You SHOULD treat the customer's CIDRs, account layout, and traffic patterns as sensitive network
  metadata and keep them in customer-controlled outputs.

## Additional Resources

- [What is Amazon VPC Lattice? (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/what-is-vpc-lattice.html)
- [VPC resources in Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/vpc-resources.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
- [Amazon VPC Lattice pricing](https://aws.amazon.com/vpc/lattice/pricing/)
- [Amazon VPC Lattice FAQs](https://aws.amazon.com/vpc/lattice/faqs/)
