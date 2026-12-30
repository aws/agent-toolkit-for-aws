# Exposing Kubernetes Services with the Amazon VPC Lattice Gateway API Controller

## Overview

Domain expertise for driving Amazon VPC Lattice from Kubernetes with the Gateway API Controller:
how Gateway API resources map to VPC Lattice constructs, the east-west-only boundary, multi-cluster
reachability with ServiceExport and ServiceImport, and the controller's policy resources for health
checks, IAM auth, access logs, and association security groups. In this workflow the controller is
the writer that reconciles manifests into VPC Lattice resources, so design review happens on the
manifests before they are applied.

The deliverable is the manifest set and the VPC Lattice-side requirements — service network,
sharing, DNS names read from route status — for the customer's own cluster workflow. Cluster
provisioning and controller installation belong to the cluster's tooling; service network layout
and sharing come from the design workflow; the Lattice semantics underneath (prefix lists, auth,
quotas) come from the expose and auth workflows.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only AWS and
`kubectl get` calls for discovery and verification; apply manifests only when the customer
explicitly asks after the manifest set is agreed.

## Table of Contents

- Overview
- The object mapping
- The east-west boundary
- Multi-cluster reachability
- Policies the controller reconciles
- Lattice semantics underneath
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## The object mapping

| Kubernetes object | VPC Lattice construct | Persona |
| --- | --- | --- |
| `GatewayClass` named `amazon-vpc-lattice` | Identifies VPC Lattice as the implementation | Infrastructure provider |
| `Gateway` | A pointer to the service network with the Gateway's name (without namespace). The controller creates that network and associates the cluster VPC only when `defaultServiceNetwork` is set, or associates the VPC when a `VpcAssociationPolicy` with `associateWithVpc: true` targets the Gateway; otherwise both are managed outside the cluster | Cluster operator |
| `HTTPRoute`, `GRPCRoute`, `TLSRoute` | A VPC Lattice service with listener, rules, and target groups | Application developer |
| Kubernetes `Service` referenced by a route | An `IP` target group of the pods behind the Service | Application developer |
| `ServiceExport` / `ServiceImport` | Publishing a Service from one cluster and consuming it in another over VPC Lattice | Application developer |

The generated FQDN is read back from the route:

```bash
kubectl get httproute {route_name} -o jsonpath='{.metadata.annotations.application-networking\.k8s\.aws/lattice-assigned-domain-name}'
```

**Constraints:**

- You MUST teach the mapping before any manifest is written: a Gateway points to a service network,
  not a load balancer, and a route materializes as a service with its own DNS name.
- You MUST ensure the service network named like the Gateway exists, and that every VPC whose
  clients call the routes is associated with it and `ACTIVE` (controller-created via
  `defaultServiceNetwork` or `VpcAssociationPolicy`, or created outside the cluster) before
  expecting any route to work; the Gateway shows `PROGRAMMED: True` once it resolves. A cluster VPC
  that only provides services needs no VPC association; associate it only when its pods also call
  services in the network.

## The east-west boundary

The controller implements east-west, service-to-service connectivity through VPC Lattice only.
North-south ingress from outside the VPC — the ALB and NLB features most Gateway API users expect —
stays with the AWS Load Balancer Controller.

**Constraints:**

- You MUST state the boundary before design; installing the controller as an ingress is the first
  thing that stalls most teams.
- You MUST route internet-facing or client-to-cluster ingress to the AWS Load Balancer Controller
  and the `applicationloadbalancer` skill.

## Multi-cluster reachability

Reaching a Service in another cluster is not a plain Service reference:

1. In the providing cluster, create a `ServiceExport` for the Kubernetes Service. The controller
   publishes its pods as a target group.
2. In the consuming cluster, create a `ServiceImport` with the same name and namespace, and reference
   it from the route's `backendRefs` (group `application-networking.k8s.aws`, kind `ServiceImport`).
3. The consuming cluster's VPC must be associated with the service network the exported service is
   in (or the service shared across accounts through AWS RAM and associated there); the providing
   cluster's VPC needs an association only if its pods also call services in the network.

Weighted `backendRefs` across a local Service and a `ServiceImport` move traffic gradually between
clusters — the same weighted routing the expose workflow describes, expressed in the route.

**Constraints:**

- You MUST design the multi-cluster manifest set as one unit — export, import, route, and policies
  — with the ordering stated: association `ACTIVE`, then export, then import, then route.
- You MUST remind the customer that VPC Lattice is Regional: every participating cluster is in the
  same Region as the service network.

## Policies the controller reconciles

| Policy resource | Targets | Reconciles to |
| --- | --- | --- |
| `TargetGroupPolicy` | `Service` or `ServiceExport` | Target group protocol, protocol version, and health check (path, port, protocol, thresholds, `statusMatch`); on a `ServiceExport` it propagates to every cluster's target group for that service |
| `IAMAuthPolicy` | `Gateway` or a route | The service network or service auth policy (`AWS_IAM` with the policy document) |
| `AccessLogPolicy` | `Gateway` or a route | Access log subscription to CloudWatch Logs, Amazon S3, or Amazon Data Firehose |
| `VpcAssociationPolicy` | `Gateway` | Security groups on the VPC association and the association's lifecycle |

A `TargetGroupPolicy` on a `ServiceExport` is the mechanism for consistent health checks across a
multi-cluster mesh:

```yaml
apiVersion: application-networking.k8s.aws/v1alpha1
kind: TargetGroupPolicy
metadata:
  name: {service_name}-health
spec:
  targetRef:
    group: application-networking.k8s.aws
    kind: ServiceExport
    name: {service_name}
  healthCheck:
    enabled: true
    path: /health
    port: {health_port}
    protocol: HTTP
    protocolVersion: HTTP1
    statusMatch: "200-299"
```

**Constraints:**

- You MUST attach health checks through `TargetGroupPolicy` (and on the `ServiceExport` in
  multi-cluster designs), not by editing target groups the controller owns. By default the
  controller reconciles only when Kubernetes objects change, so manual edits leave the target group
  out of step with the manifests; setting `RECONCILE_DEFAULT_RESYNC_SECONDS` turns on drift
  detection, which periodically restores out-of-band changes (allowed values are in the
  controller's [environment variables](https://www.gateway-api-controller.eks.aws.dev/latest/guides/environment/)
  page).
- You MUST express auth through `IAMAuthPolicy` with a policy document designed in the auth
  workflow; the same `AWS_IAM`-without-policy outage applies.

## Lattice semantics underneath

Staying Kubernetes-native does not remove the VPC Lattice prerequisites:

- Pods are `IP` targets: the pod (or node) security group must allow both VPC Lattice managed prefix
  lists (IPv4 and IPv6) on the container and health-check ports — on clusters created with
  `eksctl` or EKS Auto Mode that is the cluster security group
  (`cluster.resourcesVpcConfig.clusterSecurityGroupId` from `aws eks describe-cluster`) — and the
  target group's IP address type must match
  the pods (IPv6 pods need an IPv6 target group and a VPC with an IPv6 range).
- Callers of an `IAMAuthPolicy`-protected route must SigV4-sign for `vpc-lattice-svcs` with the pod's
  IAM role (EKS Pod Identity or IAM Roles for Service Accounts).
- The controller writes to the AWS account. Grant it the policy the controller project maintains
  (`files/controller-installation/recommended-inline-policy.json` in the
  `aws/aws-application-networking-k8s` repository) through EKS Pod Identity (recommended) or IAM
  Roles for Service Accounts, as the
  [installation guide](https://www.gateway-api-controller.eks.aws.dev/latest/guides/deploy/)
  describes — never a hand-written wildcard policy. Take the policy from the release tag that
  matches the controller version being installed, not the default branch, so the permissions match
  the controller that uses them. The controller runs as service account `gateway-api-controller` in
  namespace `aws-application-networking-system`; the Pod Identity association must name exactly
  that pair, and the role trusts `pods.eks.amazonaws.com` for `sts:AssumeRole` and
  `sts:TagSession`. Install the Gateway API CRDs before the controller, at the bundle version the
  controller release supports, as its release notes and installation guide state; a newer controller
  can reject an older CRD bundle. The Helm chart is
  `oci://public.ecr.aws/aws-application-networking-k8s/aws-gateway-controller-chart`. The controller
  infers cluster name, VPC ID, account, and Region from IMDS; when pods cannot reach IMDS (IMDSv2
  with the default hop limit of 1 on managed node groups) it fails at startup with
  `vpcId is not specified: EC2MetadataError ... status code: 401`, so raise the hop limit to 2 or
  set `CLUSTER_NAME`, `CLUSTER_VPC_ID`, `AWS_ACCOUNT_ID`, and `REGION` (Helm values `clusterName`,
  `clusterVpcId`, `awsAccountId`, `awsRegion`). Every route, target group, and rule the
  controller creates counts against the account's VPC Lattice
  quotas (target groups per Region, listeners per service, rules per listener — see the
  [VPC Lattice quotas page](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html)).
- The same service network can hold EKS routes, Lambda-backed services, and EC2 services; the
  route's consumers do not know or care what compute answers.
- A consumer outside the cluster (a Lambda function, an EC2 instance, an ECS task) reaches the
  route's assigned domain only from a VPC associated with the service network: the name resolves
  to VPC Lattice link-local addresses, which only an associated VPC delivers to VPC Lattice. A
  Lambda caller must be VPC-attached to such a VPC; callers in other networks use the hybrid
  workflow's service network endpoint.

**Constraints:**

- You MUST carry the prefix-list rule, the IP address type match, and the signing requirement into
  every manifest design instead of letting them surface as runtime failures.
- You MUST include the controller's IAM permissions and the account's quota headroom in the design.

## Troubleshooting

### The Gateway never reaches PROGRAMMED: True

No service network with the Gateway's name exists: with `defaultServiceNetwork` unset the controller
creates none, and with it set it does not match the Gateway name. Create or rename the network;
check `kubectl describe gateway` and `aws vpc-lattice list-service-networks`.

### The route has no lattice-assigned-domain-name annotation

Reconciliation has not finished (allow a minute), the Gateway is not programmed, or the route's
`parentRefs` names the wrong Gateway. Describe the route for controller events.

### Targets are unhealthy behind a route

Pod security groups lack the VPC Lattice prefix-list rule, or the `TargetGroupPolicy` health check
does not match what the container serves, or the IP address type mismatches. Fix the rule and the
policy; the controller reconciles the target group.

### Cross-cluster calls fail while in-cluster calls work

Missing `ServiceImport` in the consuming cluster, an export and import with different names or
namespaces, or the second cluster's VPC not associated with the service network. Walk the ordering:
association, export, import, route.

### Calls return 403 after adding IAMAuthPolicy

Callers are unsigned or the policy lacks an `Allow`. Route to the auth workflow; read
`resolvedUser` and `authDeniedReason` in the access log (enable it with `AccessLogPolicy`).

### An ingress from the internet does not work through the Gateway

Expected: the controller is east-west only. Use the AWS Load Balancer Controller for ingress.

### VPC Lattice services or target groups remain after teardown

The controller was removed (or could not run) before the routes and Gateway were deleted, so it
never deleted the VPC Lattice service and target group it created; a leftover service association
then blocks deleting the service network. Delete routes and Gateways while the controller still
runs, then remove the controller. To recover, delete the service network service association, then
the service, then the target group, and clear stuck finalizers on the Kubernetes objects
(`kubectl patch {kind} {name} -p '{"metadata":{"finalizers":[]}}' --type=merge`).

## Procedure

### Overview

This procedure collects the Kubernetes requirement, designs the manifest set and the VPC Lattice-
side prerequisites, and delivers them for the customer's cluster workflow with a verification plan.
It applies nothing unless the customer explicitly asks.

### Parameters

**Required:**

- **clusters**: The clusters and their VPCs, Region, and whether the controller is installed with a
  `defaultServiceNetwork`.
- **services**: Which Kubernetes Services must be reachable from where (same cluster, other
  clusters, non-Kubernetes consumers), with protocol and ports.
- **service_network**: The network to associate with (from the design workflow) and its sharing.

**Optional:**

- **auth**: Whether routes need `IAMAuthPolicy`, and the policy design from the auth workflow.
- **health_checks** and **logging**: Health check parameters and log destinations.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in Kubernetes terms.
- You MUST offer read-only discovery of existing Gateways, routes, and associations when the
  customer cannot enumerate them.

### Steps

#### 1. Review the cluster and Lattice state

```bash
kubectl get gatewayclass,gateway,httproute,grpcroute -A
kubectl get serviceexport,serviceimport -A
aws vpc-lattice list-service-network-vpc-associations --vpc-identifier {cluster_vpc_id} --region {region}
aws ec2 describe-managed-prefix-lists --filters "Name=prefix-list-name,Values=com.amazonaws.{region}.vpc-lattice" --region {region}
```

#### 2. Design the manifest set

Apply the mapping, boundary, multi-cluster, policy, and semantics sections. Produce the Gateway,
routes, exports and imports, and policy resources, plus the security-group and IAM prerequisites.

#### 3. Deliver the manifests and prerequisites

Deliver the manifests for review, with the ordering stated. A minimal route:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: {route_name}
spec:
  parentRefs:
    - name: {gateway_name}
  rules:
    - backendRefs:
        - name: {service_name}
          kind: Service
          port: {service_port}
          weight: 90
        - name: {imported_service_name}
          kind: ServiceImport
          group: application-networking.k8s.aws
          port: {service_port}
          weight: 10
```

If — and only if — the customer explicitly asks, apply in order (`kubectl apply -f`) after the
association is `ACTIVE`.

#### 4. Provide the verification plan

```bash
kubectl get gateway {gateway_name}
kubectl get httproute {route_name} -o jsonpath='{.metadata.annotations.application-networking\.k8s\.aws/lattice-assigned-domain-name}'
aws vpc-lattice list-targets --target-group-identifier {tg_id} --region {region}
```

From a pod in an associated cluster, the assigned domain name resolves to a `169.254.171.x`
address and a request (signed, if `IAMAuthPolicy` applies) succeeds. The customer can also confirm
the service, its association, and target health in the Amazon VPC console under VPC Lattice.

### Example

#### Example input

```json
{
  "clusters": "cluster-a (vpc-a) and cluster-b (vpc-b), same Region, controller installed with defaultServiceNetwork=platform",
  "services": "inventory in cluster-b must be callable from parking in cluster-a; parking must also be callable from a Lambda consumer",
  "service_network": "platform, owned by the platform account, both VPCs associated",
  "auth": "AWS_IAM, callers are the parking pod role and the Lambda role"
}
```

#### Example output

```text
cluster-b: ServiceExport inventory with a TargetGroupPolicy (HTTP1, /health, 200-299) so every
cluster's target group shares the check. cluster-a: ServiceImport inventory, HTTPRoute inventory
with parentRefs to the platform Gateway and backendRefs to the import; HTTPRoute parking for the
local Service, callable by the Lambda over the assigned domain name because the Lambda is
VPC-attached to a VPC associated with the service network. IAMAuthPolicy on each route
with the auth workflow's policy allowing the parking pod role and the Lambda role on GET; both
callers sign for vpc-lattice-svcs with their roles. Pod security groups allow the VPC Lattice IPv4
and IPv6 prefix lists on the container ports. AccessLogPolicy on the Gateway to an encrypted log
group. Ordering: association ACTIVE, export, import, routes, policies. Delivered as manifests for
review; the customer applies them through their cluster workflow.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials for the controller — the project's
  maintained `recommended-inline-policy.json` attached through Pod Identity or IRSA, reviewed by the
  customer before attachment — and for verification (`vpc-lattice:Get*` / `List*` and read-only
  `kubectl get`).
- You MUST scope pod security groups to the VPC Lattice prefix lists on the container and
  health-check ports, and express auth through `IAMAuthPolicy` designed in the auth workflow with
  callers signing under their pod roles — never shared keys in the cluster.
- You SHOULD enable `AccessLogPolicy` on every Gateway to an encrypted destination and use HTTPS
  listeners on the Gateway (the controller supports HTTPS, custom domains with ACM certificates,
  gRPC, and TLS passthrough).
- You SHOULD restrict who may create routes and policies in the cluster with Kubernetes role-based access control (RBAC), since
  each route publishes a service to every consumer of the service network.

## Additional Resources

- [Amazon VPC Lattice Gateway API Controller User Guide](https://www.gateway-api-controller.eks.aws.dev/latest/)
- [Understanding the Gateway API Controller (Gateway API Controller User Guide)](https://www.gateway-api-controller.eks.aws.dev/latest/concepts/overview/)
- [Getting started (Gateway API Controller User Guide)](https://www.gateway-api-controller.eks.aws.dev/latest/guides/getstarted/)
- [Controller installation, including the recommended IAM policy (Gateway API Controller User Guide)](https://www.gateway-api-controller.eks.aws.dev/latest/guides/deploy/)
- [API reference — TargetGroupPolicy, IAMAuthPolicy, AccessLogPolicy, VpcAssociationPolicy (Gateway API Controller User Guide)](https://www.gateway-api-controller.eks.aws.dev/latest/api-reference/)
- [Target groups in VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/target-groups.html)
- [Control traffic using security groups (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/security-groups.html)
- [Environment variables (Gateway API Controller User Guide)](https://www.gateway-api-controller.eks.aws.dev/latest/guides/environment/)
