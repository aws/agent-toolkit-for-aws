---
name: vpclattice
description: >
  Designs Amazon VPC Lattice application networking. Use to decide whether VPC Lattice fits; size
  and govern service networks across accounts with AWS RAM; publish HTTP, HTTPS, gRPC, and
  TLS-passthrough services with listeners, rules, target groups, and custom domains; share
  databases and other TCP resources through resource gateways; secure services with auth policies
  and SigV4; reach a service network from on premises, peered or Transit Gateway VPCs, and other
  Regions via endpoints; migrate from PrivateLink, load balancers, or IP routing; expose Kubernetes
  services via the Gateway API Controller; and give AI agents and Amazon Bedrock AgentCore private
  cross-account reach to MCP servers through resource configurations. Connects services across VPCs
  and accounts with no peering. Does not cover NLB-fronted endpoint services
  (privatelinkendpointservices), client-to-application or internet-facing load balancing
  (applicationloadbalancer, networkloadbalancer), or routing (transitgateway, vpcpeering, cloudwan).
version: 1
---

# Amazon VPC Lattice

## Overview

Domain expertise for Amazon VPC Lattice, the managed application networking service that connects,
secures, and monitors services and resources across VPCs and accounts without load balancers,
proxies, peering, or CIDR coordination. Use this skill to decide whether VPC Lattice fits, lay out
and govern service networks, publish services and share TCP resources, apply identity-based access
control, reach a service network from outside the associated VPC, migrate existing connectivity
onto VPC Lattice, drive it from Kubernetes, or give AI agents private access to tools and data.

Outputs are design decisions delivered as infrastructure-as-code (IaC) resource requirements the
customer applies through their own workflow, with a verification plan. The auth workflow also
returns auth policy documents. No workflow creates resources unless the customer explicitly asks
for direct execution after the design is agreed.

This skill is a router. Each customer task maps to a procedure file under `references/`. Read the
matching reference in full before acting, then follow its workflow-specific constraints and steps
together with the shared execution model and Regional scope rules below.

## Shared execution model

Apply this contract to every VPC Lattice reference:

1. **Discover with read-only calls.** Use AWS MCP operations backed by `Get`, `List`, and
   `Describe` APIs with a read-only assumed role. Use equivalent AWS CLI read commands when MCP is
   not available. MCP is an API interface, not inherently read-only; the operation and IAM role
   decide whether it can change state.
2. **Design first, then hand off.** Deliver the service network, service, resource, sharing, and
   access-control decisions as IaC resource requirements for the customer's version-controlled
   Terraform, CloudFormation, CDK, or Kubernetes manifest workflow. Review the plan or change set
   for replacement and reachability effects before the customer executes it.
3. **Create nothing unless the reference defines a write path and the customer explicitly asks.**
   Recommend IaC first. If the customer still chooses direct execution, confirm the exact call
   before running it. Enabling `AWS_IAM` auth, attaching a policy, creating an association, and
   every additional mutation require separate confirmation. A request that names the resources to
   create and tells you to proceed without asking is the confirmation for exactly those calls; run
   them in the reference's order, and confirm anything beyond what the request named. Never infer a
   mutation path for a read-only reference.
4. **Verify read-only after deployment.** Confirm association status is `ACTIVE`, DNS resolves to
   a VPC Lattice address from a consumer VPC, targets are healthy, a test request succeeds, and the
   access log shows the expected decision. Report differences instead of applying an unapproved
   corrective change.
5. **State what the agent can see.** Cross-account association, share acceptance, and consumer
   DNS resolution are visible only from the account that owns them. Frame org-level or
   consumer-side checks as conditional paths, not defaults.

## Regional scope and addressing

VPC Lattice is a Regional service: service networks, services, resource configurations, target groups, and service network VPC endpoints exist in one Region, and a consumer VPC must be in the same Region as the service network it associates with or reaches through an endpoint. Cross-Region consumption is IP-level routing between Regions (inter-Region VPC peering, Transit Gateway peering, or Cloud WAN) to a VPC in the service network's Region that holds a service network VPC endpoint (see the hybrid reference). Run every `aws vpc-lattice` command in the Region that holds the service network.

Every reference depends on the addressing model:

| Construct | Address a consumer resolves | Routable outside the associated VPC? |
| --- | --- | --- |
| Service, reached through a VPC association | Link-local `169.254.171.0/24` (IPv6 `fd00:ec2:80::/64`) | No |
| Resource configuration, reached through a VPC association | `129.224.0.0/17` (IPv6 `fd00:ec2:80::/64`) | No |
| Service or resource, reached through a service network VPC endpoint | The endpoint's own IP addresses from the consumer VPC | Yes, over peering, Transit Gateway, Direct Connect, or VPN |

Because the first two are not addresses inside either VPC — `169.254.171.0/24` is link-local, and
`129.224.0.0/17` is AWS-owned and non-routable (see
[resource configurations](https://docs.aws.amazon.com/vpc-lattice/latest/ug/resource-configuration.html))
— consumer and provider CIDRs never have to be reconciled and overlapping CIDRs work by design. Targets must allow inbound traffic from the
VPC Lattice managed prefix lists (`com.amazonaws.{region}.vpc-lattice` and
`com.amazonaws.{region}.ipv6.vpc-lattice`); the consumer's security group can never be the source
of a target rule, because traffic arrives from VPC Lattice.

## Which VPC Lattice task do you need?

| Goal | Reference |
| --- | --- |
| Decide whether a connectivity need belongs to VPC Lattice services, VPC resources, PrivateLink, a load balancer, or network routing | [choosing VPC Lattice for your application connectivity](references/choosing-vpc-lattice-for-your-application-connectivity.md) |
| Decide how many service networks to build, what each contains, who owns them, and how they are shared | [designing and governing service networks across accounts](references/designing-and-governing-service-networks-across-accounts.md) |
| Publish an HTTP, HTTPS, gRPC, or TLS-passthrough service with listeners, rules, target groups, and a custom domain | [exposing a service on VPC Lattice](references/exposing-a-service-on-vpc-lattice.md) |
| Give other VPCs and accounts private TCP access to a database, endpoint, or centralized VPC endpoints | [sharing VPC resources through resource gateways](references/sharing-vpc-resources-through-resource-gateways.md) |
| Control which identities may call which services, roll out SigV4, or explain a 403 | [securing services with auth policies and SigV4](references/securing-services-with-auth-policies-and-sigv4.md) |
| Reach a service network from on premises, from peered or Transit Gateway VPCs, or from another Region | [connecting hybrid and external networks to VPC Lattice](references/connecting-hybrid-and-external-networks-to-vpc-lattice.md) |
| Move service consumption from PrivateLink, load balancers, IP routing, or a sidecar mesh onto VPC Lattice | [migrating existing connectivity to VPC Lattice](references/migrating-existing-connectivity-to-vpc-lattice.md) |
| Drive VPC Lattice from Kubernetes with Gateway API resources, across clusters | [exposing Kubernetes services with the Gateway API Controller](references/exposing-kubernetes-services-with-the-gateway-api-controller.md) |
| Give AI agents and MCP servers private, identity-gated access to tools and data across VPCs and accounts | [connecting AI agents and MCP servers with VPC Lattice](references/connecting-ai-agents-and-mcp-servers-with-vpc-lattice.md) |

## Routing notes

- **Assessment before design.** "Should we use VPC Lattice?", "Lattice or PrivateLink?", and
  "Lattice or an ALB?" route to the choosing reference. It returns a recommendation and the next
  workflow, not a service network design.
- **Layout is the consumer-visibility contract.** Questions about how many service networks,
  centralized versus distributed ownership, RAM sharing, and which VPC sees which services route to
  the design reference. A consumer VPC holds one direct association, so the layout decides what
  every consumer can reach.
- **Services versus resources is a protocol boundary.** HTTP, HTTPS, gRPC, and TLS passthrough
  with listeners and target groups route to the expose reference. Raw TCP to a database, an IP,
  or a domain name through a resource gateway routes to the resources reference. Auth policies
  apply only to services; resource access control is the RAM share, security groups, and logs.
- **Auth is its own workflow.** `AWS_IAM` versus `NONE`, policy design, SigV4 signing, and 403
  diagnosis route to the auth reference, whichever workflow published the service. Enabling
  `AWS_IAM` without a policy denies everything.
- **Outside the associated VPC means an endpoint.** On premises, peered or Transit Gateway VPCs,
  a second service network, and other Regions route to the hybrid reference. Link-local and
  `129.224.0.0/17` addresses never leave the associated VPC; the service network VPC endpoint is
  the mechanism, and the underlying Direct Connect, VPN, Transit Gateway, or Cloud WAN path
  belongs to those skills.
- **Coexistence before cutover.** Any "we have X today and want Lattice" request routes to the
  migration reference, which registers the existing ALB or addresses as a first target and shifts
  traffic with weights while the old path stays as rollback.
- **Kubernetes is an interface, not a boundary change.** Gateway, HTTPRoute, GRPCRoute,
  ServiceExport and ServiceImport, and the controller's policy resources route to the Kubernetes
  reference. Lattice semantics — prefix lists on pod security groups, IAM auth, quotas — still
  apply underneath. Cluster and controller lifecycle belong to cluster tooling.
- **Agents pick a construct family by who runs them.** Agents the customer runs call tools through
  services with method-scoped auth policies; managed agent platforms such as Amazon Bedrock
  AgentCore reach private targets through resource configurations, where Lattice auth policies do
  not apply. Both route to the agents reference; AgentCore's own configuration belongs to Amazon
  Bedrock.
- **`ACTIVE` does not mean reachable.** An `ACTIVE` association with targets stuck unhealthy is a
  security-group problem (expose reference); `ACTIVE` with a 403 is auth; `ACTIVE` with DNS not
  resolving to a VPC Lattice address is a DNS-preference or endpoint problem (resources or hybrid
  reference). Every path verifies resolution and target health before blaming the policy.

## Security Considerations

- You MUST use ephemeral, least-privilege credentials and begin with read-only inspection. Treat an
  unknown environment as production and obtain explicit customer confirmation before any mutation
  that can alter reachability or access.
- You MUST NOT weaken the layered model: a service or resource is reachable only through an
  association or endpoint, then security groups on the association, then the service network auth
  policy, then the service auth policy, then the caller's IAM identity policy. Never disable
  `AWS_IAM`, widen a `Principal`, or add a share beyond what the customer approved.
- You MUST require every request to an `AWS_IAM` service to be SigV4-signed for the
  `vpc-lattice-svcs` service with the `x-amz-content-sha256: UNSIGNED-PAYLOAD` header, using
  ephemeral role credentials, never long-lived access keys.
- You SHOULD recommend HTTPS listeners (VPC Lattice manages the certificate for generated names;
  the customer provides an AWS Certificate Manager certificate for custom domains) and access
  logging for every service network and service, delivered to an encrypted CloudWatch Logs group,
  Amazon S3 bucket, or Amazon Data Firehose stream.
- You SHOULD prefer `VERIFIED_DOMAINS_ONLY` as the consumer private DNS preference for resource
  configurations (for AWS-owned names such as `*.amazonaws.com`, which a provider cannot verify, use
  `SPECIFIED_DOMAINS_ONLY` listing those domains), and OU-level AWS RAM shares over per-account
  shares, so new accounts inherit access under the customer's governance rather than ad hoc
  invitations.
- You SHOULD enable AWS CloudTrail for `vpc-lattice`, `ram`, and `ec2` API activity so association,
  sharing, auth policy, and endpoint changes are auditable.

## Additional Resources

- [What is Amazon VPC Lattice?](https://docs.aws.amazon.com/vpc-lattice/latest/ug/what-is-vpc-lattice.html)
- [Amazon VPC Lattice quotas](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
- [Amazon VPC Lattice posts (AWS Networking & Content Delivery Blog)](https://aws.amazon.com/blogs/networking-and-content-delivery/category/networking-content-delivery/amazon-vpc-lattice/)
- [Amazon VPC Lattice Gateway API Controller User Guide](https://www.gateway-api-controller.eks.aws.dev/latest/)
- [Amazon VPC Lattice pricing](https://aws.amazon.com/vpc/lattice/pricing/)
