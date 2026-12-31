# Exposing a Service on Amazon VPC Lattice

## Overview

Domain expertise for publishing an HTTP, HTTPS, gRPC, or TLS-passthrough service into an Amazon VPC
Lattice service network: choosing the listener protocol, selecting the target group type from the
compute that runs the service, attaching each type's prerequisites, deciding the custom domain and
certificate, and designing listener rules and weighted target groups for canary releases,
blue/green deployments, and compute migrations.

The deliverable is the service design — listeners, rules, target groups, domain and certificate
requirements, security-group prerequisites — as IaC resource requirements the customer applies
through their own workflow, plus a verification plan. Service network layout is the design
workflow; access control beyond security groups is the auth workflow.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only calls for
discovery and verification; create the service and its components only when the customer
explicitly asks for direct execution after the design is agreed.

## Table of Contents

- Overview
- Choosing the listener
- Choosing the target group type
- Security groups on the targets
- Custom domain and certificate
- Rules and weighted routing
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## Choosing the listener

| Listener | Use when | Notes |
| --- | --- | --- |
| HTTPS | Default for anything HTTP-based; required for gRPC and HTTP/2 | VPC Lattice provisions and manages the certificate for the generated FQDN; a custom domain needs an AWS Certificate Manager (ACM) certificate |
| HTTP | Plaintext inside the service network is acceptable | Not available with gRPC or HTTP/2 protocol versions |
| TLS | The application must terminate TLS itself, or the protocol is not HTTP (for example WebSockets) | TLS passthrough; target groups must use the `TCP` protocol (`INSTANCE`, `IP`, or `ALB` targets, not `LAMBDA`); no listener rules on the request; the service must have a custom domain, matched as the SNI, so decide it before creating the service; auth policies can only allow anonymous principals; connections last at most 10 minutes |

A service holds a bounded number of listeners (see the quotas page). VPC Lattice negotiates HTTP/1.1
or HTTP/2 with the client through Application-Layer Protocol Negotiation and does not require
listener and target protocols to match — but the target group's protocol version does constrain
what the targets receive: gRPC and HTTP/2 target groups accept only HTTPS listeners and only
`INSTANCE` or `IP` targets, and a gRPC request to an HTTP/1.1 target group fails.

**Constraints:**

- You MUST default to HTTPS and justify any HTTP listener.
- You MUST select the target group protocol version (`HTTP1`, `HTTP2`, `GRPC`) from what the
  targets speak, and verify the request-to-target combination is supported before designing rules.
- You MUST use a TLS listener with a target group whose protocol is `TCP` for WebSockets or any non-HTTP protocol; VPC
  Lattice does not natively support WebSockets on HTTP listeners.

Connection behavior shapes long-lived and high-volume clients: services have a configurable idle
timeout (`idleTimeoutSeconds`, set per service on create or update) and a fixed maximum connection
lifetime that is not adjustable, plus per-service, per-Availability-Zone bandwidth and request-rate
defaults that can be raised on request. Read the current values from the
[VPC Lattice quotas page](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html).

**Constraints:**

- You MUST tell the customer that every connection is closed at the maximum lifetime regardless of
  activity, and design streaming or long-polling clients to reconnect; raise the idle timeout only
  for clients that genuinely sit idle between requests.
- You MUST check expected peak request rate and bandwidth per AZ against the current defaults and
  state any increase the customer must request.

## Choosing the target group type

Select from the compute, then attach the type's prerequisites:

| Compute | Target type | Prerequisites and limits |
| --- | --- | --- |
| EC2 instances, Auto Scaling group | `INSTANCE` | Health checks probe the instance; register by instance ID |
| ECS tasks, EKS pods, any IP in the target VPC | `IP` | Addresses must be in the target group's VPC and match its IP address type; VPC endpoints and public IPs cannot be registered; ECS registers tasks at launch, EKS through the Gateway API Controller |
| Lambda function | `LAMBDA` | One function per target group; no health checks; not usable with gRPC |
| Existing internal Application Load Balancer | `ALB` | One internal ALB per target group, reusable by a bounded number of VPC Lattice services (see the target groups documentation); the ALB needs a listener whose port matches the target group port; keeps the ALB's cost and operation |

The target type is separate from the target group protocol (`HTTP`, `HTTPS`, or `TCP`) and the
protocol version; set all three.

Routing is round-robin per target group with AZ affinity. If every target in a group is unhealthy,
VPC Lattice fails open and routes to all of them. Target groups are Regional resources in the
service owner's account: a rule can only reference a target group in the same account as the
service. Target groups per service and targets per target group are bounded by adjustable quotas on
the [VPC Lattice quotas page](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html).

**Constraints:**

- You MUST select the target type from the compute, not from habit, and state its limits — Lambda
  has no health checks and cannot serve gRPC; ALB keeps the load balancer alive.
- You MUST use `ALB` (not `IP`) to reach addresses outside the target group's VPC.
- You MUST NOT change a target group's type after creation; it is immutable. Create a new group.
- You MUST attach an Auto Scaling group to its `INSTANCE` target group as a traffic source of type
  `vpc-lattice` instead of registering instances; EC2 Auto Scaling registers and deregisters them,
  so the launch template must carry the security group with the prefix-list rule.
- You MUST link an ECS service to an `IP` target group through its `vpcLatticeConfigurations`:
  `targetGroupArn`, `portName` (the `name` of a `portMappings` entry in the task definition), and
  `roleArn` — the ECS infrastructure role trusted by `ecs.amazonaws.com` with
  `AmazonECSInfrastructureRolePolicyForVpcLattice`, not the task role. Tasks use `awsvpc` mode.
- You MUST, when IaC builds a `LAMBDA` target group, grant `vpc-lattice.amazonaws.com`
  `lambda:InvokeFunction` on the function with `SourceArn` set to the target group ARN; only the
  console and CLI add it. Set `lambdaEventStructureVersion`: `V2` passes multi-value headers and
  query strings as lists plus a `requestContext` (service, service network, and target group ARNs,
  `identity.sourceVpcArn`, the principal); `V1` folds them into strings. The response must carry
  `statusCode`, `headers`, and `isBase64Encoded`; `body` is optional.
- You MUST, for an IPv6 `IP` target group, register the targets' IPv6 addresses and make the
  application listen on IPv6 too (for example `[::]:80`), or the targets fail health checks. One
  rule can weight across an IPv4 and an IPv6 target group that point at the same hosts.

## Security groups on the targets

Traffic reaches targets from VPC Lattice, not from the client, so the client's security group can
never be the source. Targets must allow inbound traffic on the target port and the health-check port
from the VPC Lattice managed prefix lists:

```bash
aws ec2 describe-managed-prefix-lists \
  --filters "Name=prefix-list-name,Values=com.amazonaws.{region}.vpc-lattice,com.amazonaws.{region}.ipv6.vpc-lattice" \
  --region {region}
```

The most common silent failure of this workflow is targets stuck unhealthy because this rule is
missing.

For the same reason the target sees a VPC Lattice address as the TCP source. The client IP arrives
in `x-forwarded-for` (with `x-forwarded-port` and `x-forwarded-proto`), and the caller in the identity
headers `x-amzn-lattice-identity`, `x-amzn-lattice-identity-tags`, `x-amzn-lattice-network`
(`SourceVpcArn`), and `x-amzn-lattice-target`, which VPC Lattice strips from incoming requests so
clients cannot spoof them.

**Constraints:**

- You MUST include, in every design, an inbound rule on the target security group from both prefix
  lists (IPv4 and IPv6) for the target and health-check ports.
- You MUST NOT hardcode `169.254.171.0/24` in a rule when the prefix list can be referenced; the
  prefix lists are maintained by AWS.
- You MUST also include, when the consumer's security groups restrict egress, an outbound rule from
  clients to the prefix list on the listener port, and, when the consumer VPC association has
  security groups, an inbound rule on them from the client VPC CIDR or client security groups on the
  listener port; without it no client in that VPC reaches VPC Lattice.

## Custom domain and certificate

Every service gets a generated FQDN of the form
`{service_name}-{service_id}.{partition_id}.vpc-lattice-svcs.{region}.on.aws`. A custom domain is
optional and constrained:

| Constraint | Consequence |
| --- | --- |
| One custom domain per service, set at creation | Collect the domain decision before anything is created |
| Immutable after creation | A change is a new service |
| Unique within a service network | Two services in one network cannot share a name |
| HTTPS on a custom domain needs a matching ACM certificate | No fallback certificate; every HTTPS request to the custom name fails without it |
| The custom name must map to the generated FQDN in DNS | A Route 53 alias or CNAME in a hosted zone associated with the consumer VPCs, or the name never resolves; an alias needs both A and AAAA records targeting the service's `dnsEntry.domainName` and `dnsEntry.hostedZoneId` with `EvaluateTargetHealth` false |

**Constraints:**

- You MUST collect the custom domain decision and the certificate ARN up front, and deliver the DNS
  records with the design.
- When the request asks for clients to reach the service by its custom domain and tells you to
  proceed without asking, the private hosted zone associated with the client VPCs and its A and
  AAAA alias records are part of what the request named: create them with the service instead of
  handing them back as a requirement.
- You MUST NOT design an HTTPS custom domain without an ACM certificate whose name matches.

## Rules and weighted routing

Each listener has a default rule (no conditions, evaluated last) and a bounded number of additional
rules (see the quotas page), evaluated from lowest priority value to highest. Conditions match path
(prefix or exact), method (exact), or header (exact, prefix, or contains); actions are `forward` to
one or more target groups with a relative weight per group, or `fixed-response`.

Weighted forwarding is how the service supports staged rollouts inside one service:

| Rollout | Rule design |
| --- | --- |
| Canary | Default rule forwards to `current` (weight 95) and `candidate` (weight 5); shift weights as the candidate proves out |
| Blue/green | Two target groups, weights flipped in one update; the old group stays registered as rollback |
| Compute migration (EC2 to ECS or Lambda) | Old and new compute in separate target groups of the right type, weighted across; remove the old group after verification |
| Path or method split | Rules by `pathMatch` or `method` forwarding to specialized target groups, priorities set explicitly |

**Constraints:**

- You MUST set explicit priorities and state the evaluation order in the design; a catch-all
  prefix rule with a low priority value shadows every rule after it.
- You MUST keep the previous target group registered, at weight 0 if needed, until the new one is
  verified; removing it in the same step that shifts traffic deletes the rollback.
- You MUST check the design against the listener and rule quotas and state any increase required.

## Troubleshooting

### Targets are unhealthy and requests fail or time out

The target security group does not allow the VPC Lattice prefix lists on the target or health-check
port, the health-check path, port, or protocol does not match what the target serves, or, in an
IPv6 target group, the application listens only on IPv4. Fix the rule first, then the health check;
verify with `get-target-group` and `list-targets`.

### HTTPS requests to the custom domain fail while the generated FQDN works

No ACM certificate matches the custom name. VPC Lattice provides no fallback. Attach a matching
certificate to the service or the HTTPS listener.

### The custom domain does not resolve

The alias or CNAME to the generated FQDN is missing from the hosted zone the consumer VPC resolves
(or only the A alias exists and the client asks for AAAA), or the consumer VPC lacks DNS resolution
and DNS hostnames. Create the record; verify with a lookup from a consumer VPC.

### gRPC calls fail while HTTP calls succeed

The target group protocol version is `HTTP1`, or the listener is HTTP. gRPC requires an HTTPS
listener and a `GRPC` target group with `INSTANCE` or `IP` targets.

### A listener rule never matches

A rule with a lower priority value and a broader prefix shadows it, or a header match is case
sensitive where the traffic is not. Read the rules in priority order and adjust.

### Long-lived connections drop at a fixed interval

Services have a maximum connection lifetime that is not adjustable; the access log shows
`failureReason: ConnectionDurationExceeded`. Design the client to reconnect, or use a VPC resource
for a raw-TCP flow that must stay open (resources have no lifetime limit, only an idle timeout —
current values on the quotas page).

### The candidate target group receives no traffic

Its weight is 0, or the default rule was not updated and the weighted rule has a condition the
traffic does not meet. Confirm the rule that carries the weights is the one traffic reaches.

## Procedure

### Overview

This procedure collects the service requirement, designs listener, target groups, security-group
prerequisites, domain and certificate, and rules, and delivers IaC requirements with a verification
plan. It creates nothing unless the customer explicitly asks for direct execution.

### Parameters

**Required:**

- **protocol**: HTTP, HTTPS, gRPC, or TLS passthrough, and the port.
- **compute**: What runs the service — instances or an Auto Scaling group, ECS tasks, EKS pods,
  Lambda functions, or an existing internal ALB — with its VPC and ports.
- **service_network**: The service network to associate with (or the design workflow's output).
- **rollout**: How new versions reach consumers — single switch, canary, blue/green, compute
  migration.

**Optional:**

- **custom_domain** and **certificate_arn**: The name consumers should call and its ACM certificate.
- **routing**: Path, method, or header splits to specialized target groups.
- **health_check**: Path, port, protocol, and thresholds when the defaults do not fit.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain application terms, and ask the
  custom-domain question explicitly because it cannot be changed later.
- You MUST offer read-only discovery of the existing service network, prefix lists, and target
  compute when the customer cannot enumerate them.

### Steps

#### 1. Review the environment

```bash
aws vpc-lattice get-service-network --service-network-identifier {service_network_id} --region {region}
aws ec2 describe-managed-prefix-lists --filters "Name=prefix-list-name,Values=com.amazonaws.{region}.vpc-lattice" --region {region}
aws ec2 describe-security-groups --group-ids {target_security_group_id} --region {region}
```

#### 2. Design the service

Apply the listener, target-type, security-group, domain, and rules sections. Record every
prerequisite the customer must satisfy before the service can be healthy.

#### 3. Deliver IaC requirements

State, for the customer's workflow: the service (name, auth type, custom domain, certificate), the
listener (protocol, port, default action), each target group (type, protocol, protocol version,
port, VPC, health check), the registrations, the rules with priorities and weights, the security
group rules, the service network association, and the DNS record.

**Implementing the design.** Deliver the components below through the customer's IaC workflow in
this order — target groups and their registrations first, then the service, then the listener with
its default action and rules, then the service network association — so nothing is published before
it has healthy targets to route to; for ECS, attach the infrastructure role's policy before the ECS
service is created. CloudFormation cannot resolve a managed prefix-list ID from its name, and
`AWS::EC2::Instance` returns no IPv6 address, so pass them as parameters or look them up with a
custom resource (`ec2:DescribeManagedPrefixLists`, `ec2:DescribeInstances`); Terraform uses the
`aws_ec2_managed_prefix_list` data source. Field sets differ by target type: a `LAMBDA` target
group takes no port, protocol, protocol version, or VPC; an `ALB` target group takes no health check and, because
HTTP/2 and gRPC accept only `INSTANCE` or `IP` targets, only `HTTP1`; a target group with the `TCP`
protocol is valid only behind a TLS listener and cannot be `LAMBDA`. Build each configuration from the
[TargetGroupConfig API reference](https://docs.aws.amazon.com/vpc-lattice/latest/APIReference/API_TargetGroupConfig.html)
for the type in the design rather than from a generic template.

| Component | CloudFormation | Terraform (hashicorp/aws) |
| --- | --- | --- |
| Target group and target registration | [`AWS::VpcLattice::TargetGroup`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-targetgroup.html) | [`aws_vpclattice_target_group`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_target_group), [`aws_vpclattice_target_group_attachment`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_target_group_attachment) |
| Service (auth type, custom domain, certificate) | [`AWS::VpcLattice::Service`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-service.html) | [`aws_vpclattice_service`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service) |
| Listener with default action | [`AWS::VpcLattice::Listener`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-listener.html) | [`aws_vpclattice_listener`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_listener) |
| Listener rules (path, method, header; weighted forward) | [`AWS::VpcLattice::Rule`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-rule.html) | [`aws_vpclattice_listener_rule`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_listener_rule) |
| Service network association | [`AWS::VpcLattice::ServiceNetworkServiceAssociation`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-servicenetworkserviceassociation.html) | [`aws_vpclattice_service_network_service_association`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service_network_service_association) |

Direct execution is the exception: it needs the customer's explicit confirmation per call, follows
the same order, and uses the [AWS CLI `vpc-lattice` commands](https://docs.aws.amazon.com/cli/latest/reference/vpc-lattice/).

#### 4. Provide the verification plan

Read-only, from the service owner's account and from a consumer VPC:

```bash
aws vpc-lattice get-service-network-service-association --service-network-service-association-identifier {association_id} --region {region}
aws vpc-lattice list-targets --target-group-identifier {tg_id} --region {region}
aws vpc-lattice get-service --service-identifier {service_id} --query dnsEntry --region {region}
```

From a client in an associated VPC, the generated FQDN (and the custom domain, if any) resolves to
a `169.254.171.x` address and a test request returns the expected status. The customer can also
open the VPC Lattice service in the Amazon VPC console and confirm the association, listener, and
target health on the service's Routing and Associations tabs.

### Example

#### Example input

```json
{
  "protocol": "HTTPS 443, gRPC to the targets",
  "compute": "ECS tasks in vpc-0abc, port 50051, plus a Lambda fallback endpoint for health status only",
  "service_network": "sn-payments",
  "rollout": "canary from ECS v1 to ECS v2",
  "custom_domain": "ledger.payments.example.internal",
  "certificate_arn": "arn:aws:acm:{region}:{account_id}:certificate/{certificate_id}"
}
```

#### Example output

```text
Service ledger with an HTTPS:443 listener, AWS_IAM auth (policy from the auth workflow), custom
domain ledger.payments.example.internal with the matching ACM certificate, and an alias record to
the generated FQDN in the payments private hosted zone. Two IP target groups (GRPC protocol
version, port 50051, vpc-0abc) for ECS v1 and v2, registered at launch through each ECS service's
vpcLatticeConfigurations (named port mapping, ECS infrastructure role); a
LAMBDA target group cannot serve gRPC, so the health-status function is exposed on a separate
HTTP/1.1 path rule instead. Default rule forwards v1 weight 95, v2 weight 5, shifting to 100 after
verification with v1 kept at weight 0 as rollback. Task security group allows the VPC Lattice IPv4
and IPv6 prefix lists on 50051. Delivered as IaC requirements; verify association ACTIVE, targets
healthy, DNS to 169.254.171.x from a consumer task, and a signed gRPC call succeeding.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials; design and verification need only
  `vpc-lattice:Get*` and `vpc-lattice:List*` plus Amazon EC2 `Describe*`, and direct execution
  needs the specific `vpc-lattice:Create*` and `vpc-lattice:RegisterTargets` actions on the named
  resources — never a service-wide wildcard. The principal that creates the first VPC Lattice
  resource in an account, IaC role or direct execution, also needs `iam:CreateServiceLinkedRole`,
  because VPC Lattice then creates `AWSServiceRoleForVpcLattice`; access logs to Firehose need it
  too.
- You MUST scope target security groups to the VPC Lattice prefix lists on the target and
  health-check ports only, and remove any broader inbound rule the service does not need.
- You SHOULD publish with `AWS_IAM` auth and hand the policy to the auth workflow rather than
  `NONE`; a `NONE` service is reachable by every client in every associated VPC.
- You SHOULD use HTTPS listeners, an ACM certificate for custom domains, and HTTPS target groups
  where the targets can terminate TLS, and enable service access logs to an encrypted destination.

## Additional Resources

- [Services in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/services.html)
- [Listeners for your VPC Lattice service (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/listeners.html)
- [Listener rules for your VPC Lattice service (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/listener-rules.html)
- [Target groups in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/target-groups.html)
- [Configure a custom domain name for your VPC Lattice service (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-custom-domain-name.html)
- [Control traffic using security groups (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/security-groups.html)
- [Quotas for Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
