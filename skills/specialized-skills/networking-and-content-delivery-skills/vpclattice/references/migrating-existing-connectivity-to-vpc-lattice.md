# Migrating Existing Connectivity to Amazon VPC Lattice

## Overview

Domain expertise for moving service consumption onto Amazon VPC Lattice from whatever carries it
today — AWS PrivateLink endpoint services, internal Application or Network Load Balancers,
IP-routable paths over VPC peering, AWS Transit Gateway, or AWS Cloud WAN, direct instance
addresses, or sidecar-based service meshes — without an outage and without losing what the current
pattern silently provides. The main work is deriving the requirements from the existing setup;
the mechanics are deliberately incremental, with VPC Lattice running in parallel and the old path
kept as rollback.

The deliverable is the derived requirements, the target service design (produced through the
expose, resources, and auth workflows), and a staged per-service cutover plan with hold points,
rollback, and cleanup that the customer's own team executes. Deliberately retained paths are
recorded as exceptions, not leftovers.

Follow the [shared execution model and Regional scope rules](../SKILL.md). This workflow performs
no writes; its AWS calls are read-only discovery and verification.

## Table of Contents

- Overview
- Deriving requirements from the current pattern
- Mapping what the old pattern provided
- The cutover mechanics
- Stepping stones and their retirement
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## Deriving requirements from the current pattern

The requirements live in the existing setup, not in a document. For each service being migrated,
read the consumption path with read-only calls and ask what the estate cannot say:

| Current pattern | Read | Ask |
| --- | --- | --- |
| PrivateLink endpoint service | `aws ec2 describe-vpc-endpoint-service-configurations`, `describe-vpc-endpoint-service-permissions`, `describe-vpc-endpoint-connections`; the NLB's listeners and target groups | Which consumers are deliberate; which allowlisted principals are stale |
| Internal ALB or NLB | `aws elbv2 describe-load-balancers`, `describe-listeners`, `describe-rules`, `describe-target-groups`, `describe-target-health` | Which listener rules encode routing consumers depend on |
| IP routing over peering, Transit Gateway, or Cloud WAN | Route tables targeting the path; security groups and NACLs; the DNS names or addresses consumers call | Which flows on the path are service calls versus other traffic that stays |
| Direct instance addresses | Security groups, consumer configuration | Which consumers hardcoded addresses |
| Sidecar mesh | Mesh routing rules, mutual TLS policies, retry and timeout settings | Which mesh features are load-bearing |

**Constraints:**

- You MUST inventory the actual consumption path per service before proposing the target; a
  migration designed from an architecture diagram misses the controls that live only in the setup.
- You MUST confirm with the customer which consumers, allowlist entries, and rules are deliberate;
  the estate cannot distinguish intent from accumulation.

## Mapping what the old pattern provided

Each thing the current pattern provides implicitly must be consciously mapped to VPC Lattice or
consciously dropped:

| Provided today by | Becomes on VPC Lattice |
| --- | --- |
| Endpoint service allowlist (principals) | Service auth policy statements per principal, org, or tag (auth workflow) |
| Endpoint service acceptance-required | RAM share scope plus auth policy; there is no per-connection acceptance |
| NLB or ALB health checks | Target group health checks per target group |
| ALB listener rules (path, host, header) | Listener rules with path, method, and header conditions; host-based routing becomes separate services or a custom domain per service |
| ALB TLS termination and certificate | HTTPS listener; VPC Lattice manages the certificate for the generated name, the customer's ACM certificate for a custom domain |
| Consumers' hardcoded endpoint DNS names or IPs | The service's custom domain, with an alias to the generated FQDN, so the name consumers call survives the migration |
| Security groups on the NLB or on instances | Security groups on the VPC association (consumer side) and prefix-list rules on targets (provider side) |
| Mesh mutual TLS (mTLS) identity | SigV4 signing against `vpc-lattice-svcs` with the workload's IAM role |
| Mesh retries, timeouts, circuit breaking | Not provided by VPC Lattice; stays in the client library or is dropped deliberately |
| Bidirectional reachability over the network path | Not provided; services are request-response and resources are unidirectional — flows needing callbacks stay on the network path |

**Constraints:**

- You MUST produce this mapping per service and have the customer sign off on every "dropped
  deliberately" row before the target design is produced.
- You MUST NOT let an allowlist, a health check, or a DNS contract disappear by omission; each is
  a security or availability regression that succeeds technically.

## The cutover mechanics

VPC Lattice runs in parallel with the existing path throughout. Per service:

1. **Register what exists as the first target**: an internal ALB as an `ALB` target group, an
   NLB's or instances' addresses as `IP` targets (within the target VPC), or the compute directly
   where its type allows. Both paths now serve identical backends.
2. **Publish the service** into the service network with the mapped listener rules, health checks,
   auth policy, and custom domain (expose and auth workflows). Nothing consumes it yet.
3. **Verify the Lattice path**: association `ACTIVE`, targets healthy, the name resolving to a VPC
   Lattice address from a consumer VPC, a signed test request succeeding, the access log recording
   it.
4. **Switch consumers by name**: point the DNS name consumers call at the VPC Lattice service (the
   custom domain's alias), or update consumer configuration where names were hardcoded. Where a
   consumer can weight between old and new, shift gradually; where DNS is the switch, lower TTLs
   first and switch per consumer group.
5. **Hold** until every consumer group's traffic appears in the access log and the old path shows
   only deliberately retained flows.
6. **Decommission** the superseded endpoint service, load balancer, or route entries — never in the
   same step as the switch. Retained paths are recorded as exceptions.

Rollback at any point before step 6 is pointing the name back at the old path, which is still
there.

**Constraints:**

- You MUST keep steps 4 and 6 in separate stages with a hold between them; enabling the new path
  and removing the old one together deletes the rollback.
- You MUST use the access log as the evidence that a consumer group has moved; a DNS change is not
  proof of traffic.
- You MUST deliver the plan as IaC and configuration requirements for the customer's workflow,
  with the switch and its reverse stated per consumer group.

## Stepping stones and their retirement

Registering the existing ALB or NLB addresses as the first target is a stepping stone: it keeps
the migration safe but retains the load balancer's cost and operation. Plan the second hop:

| Stepping stone | Later hop |
| --- | --- |
| `ALB` target group in front of instances or containers | `INSTANCE` or `IP` target groups on the same compute, weighted alongside the ALB group until proven, then the ALB group removed and the ALB decommissioned |
| `IP` targets pointing at an NLB's backends | The same, with the NLB decommissioned after the weight shift |
| ALB host-based rules collapsed onto one service | Separate services per host, with separate custom domains, when the listener-rule quota or ownership calls for it |

**Constraints:**

- You MUST record the stepping-stone hop in the plan with its own verification gate; a migration
  that stops at the stepping stone leaves the load balancer billing indefinitely.
- You MUST NOT remove the stepping stone before the compute-native target group carries verified
  traffic.

## Troubleshooting

### Consumers still reach the old path after the switch

DNS TTL not yet expired, or a consumer hardcoded the endpoint DNS name or IP. Lower TTLs ahead of
the switch and inventory hardcoded names before it; read the access log for which consumers moved.

### A consumer that worked on PrivateLink gets 403 on VPC Lattice

Its principal was in the endpoint service allowlist but not mapped into the auth policy, or it is
not signing. Read `resolvedUser` and `authDeniedReason` (auth workflow) and check the mapping table.

### Targets are healthy on the ALB but unhealthy on VPC Lattice

The VPC Lattice health check differs from the ALB's, or the target security group lacks the VPC
Lattice prefix-list rule. Match the health check and add the rule (expose workflow).

### A flow stopped working that nobody migrated

It was a callback or a non-service flow riding the network path that got removed in cleanup, or a
mesh feature (retry, timeout) that was load-bearing. Restore the retained path or the client-side
behavior; re-run the mapping table.

### The load balancer is still running six months later

The stepping-stone hop was never planned. Add the compute-native target group, weight across,
verify, remove.

### Old endpoint services and DNS records keep resurfacing

Cleanup never finished and retained exceptions were not recorded. Reconcile against the
exception list; everything else is removed after verification.

## Procedure

### Overview

This procedure reviews the current consumption path, maps what it provides, obtains the target
design from the expose, resources, and auth workflows, and delivers the staged per-service cutover
plan. It performs no writes.

### Parameters

**Required:**

- **services**: The services to migrate, their current pattern (endpoint service, ALB or NLB,
  network path, addresses, mesh), and read-only access to inspect each.
- **consumers**: Who calls each service, from which VPCs and accounts, and by which DNS name or
  address.
- **constraints**: Maintenance windows, risk tolerance, whether consumers can weight between paths,
  and flows that must stay on the network path.

**Optional:**

- **service_network**: The target network (from the design workflow) if it exists.
- **retire**: Load balancers, endpoint services, or routes the customer wants gone at the end.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain operational terms.
- You MUST offer read-only discovery of the current pattern per service when the customer cannot
  enumerate it.

### Steps

#### 1. Review the current consumption path

Per service, read the pattern with the commands in the deriving table:

```bash
aws ec2 describe-vpc-endpoint-service-permissions --service-id {endpoint_service_id} --region {region}
aws elbv2 describe-rules --listener-arn {listener_arn} --region {region}
aws elbv2 describe-target-health --target-group-arn {target_group_arn} --region {region}
aws ec2 describe-route-tables --filters "Name=route.transit-gateway-id,Values={tgw_id}" --region {region}
```

#### 2. Map what the pattern provides and confirm

Apply the mapping table; confirm every "becomes" and every "dropped deliberately" with the
customer.

#### 3. Obtain the target design

Hand the mapped requirements to the expose workflow (listeners, target groups, custom domain,
rules), the resources workflow (TCP resources), and the auth workflow (allowlist to policy). Do not
design them here.

#### 4. Deliver the cutover plan

Apply the cutover mechanics per service, grouped by consumer population with expectations, the
access-log evidence that gates each hold, rollback, the stepping-stone hop, cleanup, and the
retained-exception record.

#### 5. Provide the verification plan

Read-only on both paths during the hold:

```bash
aws vpc-lattice list-targets --target-group-identifier {tg_id} --region {region}
aws logs filter-log-events --log-group-name {access_log_group} --filter-pattern '{ $.serviceArn = "{service_arn}" }' --region {region}
aws elbv2 describe-target-health --target-group-arn {old_target_group_arn} --region {region}
```

State that a DNS switch is not traffic: each consumer group holds until its requests appear in the
VPC Lattice access log and stop appearing on the old path.

### Example

#### Example input

```json
{
  "services": "orders: PrivateLink endpoint service in front of an NLB, 6 consumer accounts allowlisted; catalog: internal ALB with host- and path-based rules reached over Transit Gateway",
  "consumers": "orders called as orders.svc.example.internal by 6 accounts; catalog called by 3 VPCs via the ALB DNS name",
  "constraints": "no outage; consumers cannot weight; the Transit Gateway also carries backup traffic that stays"
}
```

#### Example output

```text
orders: the six allowlisted principals map to service auth policy statements (two are stale and
dropped after confirmation); NLB health checks map to an IP target group on the NLB's backends;
the name orders.svc.example.internal becomes the service's custom domain with an alias to the
generated FQDN. Consumers switch by DNS per account after TTLs drop to 60s, holding until each
account appears in the access log; the endpoint service is deleted after the last hold. catalog:
the ALB registers as an ALB target group (stepping stone); host rules become two services with
custom domains; path rules become listener rules with explicit priorities. After the switch, IP
target groups on the ALB's backends are weighted in and the ALB retired. The Transit Gateway
stays — backup traffic is a recorded retained exception; only the catalog service routes are
removed. Delivered as IaC and configuration requirements with per-group rollback.
```

## Security Considerations

- You MUST use ephemeral, least-privilege, read-only credentials; this workflow needs Amazon EC2
  and Elastic Load Balancing `Describe*`, `vpc-lattice:Get*` / `List*`, and
  `logs:FilterLogEvents` on the access log group.
- You MUST map every allowlist and security-group control to its VPC Lattice equivalent before the
  switch; a migration that widens who can call a service is a security regression even when
  traffic flows.
- You MUST preserve the rollback path until each consumer group's verification passes, and treat
  cleanup of superseded endpoint services, load balancers, and routes as part of the security
  outcome — an unmanaged second consumption surface outlives the migration otherwise.
- You SHOULD move to `AWS_IAM` with SigV4 as part of the migration rather than carrying `NONE`
  forward, staged per the auth workflow so consumers that have not shipped signing are not broken.

## Additional Resources

- [Connectivity within AWS — onboarding services from existing connectivity patterns (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
- [Target groups in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/target-groups.html)
- [Services in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/services.html)
- [Configure a custom domain name for your VPC Lattice service (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/service-custom-domain-name.html)
- [Control access to VPC Lattice services using auth policies (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/auth-policies.html)
- [Access logs for VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/monitoring-access-logs.html)
