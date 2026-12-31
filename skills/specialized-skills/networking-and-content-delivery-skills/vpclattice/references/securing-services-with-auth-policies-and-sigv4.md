# Securing Amazon VPC Lattice Services with Auth Policies and SigV4

## Overview

Domain expertise for controlling which identities may call which Amazon VPC Lattice services:
the layered model from association security groups through the service network auth policy to the
service auth policy, how authorization actually evaluates, the staged rollout from a permissive
request-attribute policy to principal-based conditions as consumers adopt Signature Version 4
(SigV4) signing, and the diagnosis of a 403.

The deliverable is the policy design with policy documents for the network and service layers, the
signing requirements per consumer, and a verification plan built on access logs. Publishing the
service itself is the expose workflow; resource configurations are out of scope because auth
policies do not apply to them.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only calls for
discovery and verification; enable `AWS_IAM` and attach policies only when the customer explicitly
asks for direct execution after the design is agreed — and only in the order this reference states.

## Table of Contents

- Overview
- The layered model and how evaluation works
- Policy design
- Staged rollout
- Client-side signing
- Reading a 403
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## The layered model and how evaluation works

A request to a service passes four gates. A deny at any gate produces the same
`AccessDeniedException` to the caller; only the access log says which:

| Layer | Controlled by | Scope |
| --- | --- | --- |
| Security groups on the VPC association (or endpoint) | Service network owner (consumer side) | Which clients in the VPC may reach VPC Lattice at all |
| Service network auth policy | Service network owner | Coarse boundary across every service in the network |
| Service auth policy | Service owner | Fine-grained rules for one service, including path and method |
| Caller's IAM identity-based policy | The caller's account | The principal must be allowed `vpc-lattice-svcs:Invoke` on the service |

Evaluation, when the auth type is `AWS_IAM`: everything is implicitly denied; the request needs an
explicit `Allow` from the caller's identity policy, from the network policy (if the network is
`AWS_IAM`), and from the service policy (if the service is `AWS_IAM`); an explicit `Deny` anywhere
wins. A layer set to `NONE` passes. Setting `AWS_IAM` without attaching a policy denies all traffic.

**Constraints:**

- You MUST attach the policy before enabling `AWS_IAM`: `put-auth-policy` accepts a policy while
  the auth type is still `NONE` (it reports `state: Inactive`) and the policy takes effect the
  moment the auth type flips. Enabling `AWS_IAM` first opens a deny-all window.
- You MUST NOT describe the service policy as sufficient on its own; the caller's identity policy
  must also allow `vpc-lattice-svcs:Invoke`.

## Policy design

Auth policies are IAM resource policies attached with `put-auth-policy` (one per network, one per
service, size-bounded per the quotas page, no newlines when passed through the CLI). The action is
`vpc-lattice-svcs:Invoke`; the resource is the service ARN, optionally with a path suffix:
`{service_arn}/rates`, `*/rates`, or `*/*`; gRPC uses `{service_arn}/{package.service}/{method}`.

Condition keys, all available to anonymous callers and all but the query string to gRPC:

| Condition key | Filters by |
| --- | --- |
| `vpc-lattice-svcs:RequestMethod` | HTTP method (gRPC is always `POST`) |
| `vpc-lattice-svcs:RequestPath` | Path portion of the URL |
| `vpc-lattice-svcs:RequestHeader/{header-name}` | Header name and value |
| `vpc-lattice-svcs:RequestQueryString/{key}` | Query string key and value (not gRPC) |
| `vpc-lattice-svcs:Port` | Service port |
| `vpc-lattice-svcs:ServiceNetworkArn`, `vpc-lattice-svcs:ServiceArn` | Receiving network or service |
| `vpc-lattice-svcs:SourceVpc`, `vpc-lattice-svcs:SourceVpcOwnerAccount` | Calling VPC or its account |
| `aws:PrincipalOrgID`, `aws:PrincipalTag/{key}`, `aws:ResourceTag/{key}`, `aws:PrincipalType` | Global keys: organization, caller tags, service tags, `Anonymous` |
| `aws:PrincipalAccount`, `aws:PrincipalOrgPaths` | Global keys: caller's account (`anonymous` when unsigned); organization path, multivalued, so `ForAnyValue:StringLike` with `o-…/r-…/ou-…/*` for an OU and its children |

Design by layer:

- **Network policy**: who may enter at all. At stage 1 it can only use attributes unsigned
  traffic carries (`SourceVpc`, `SourceVpcOwnerAccount`, `RequestMethod`, `RequestPath`) — an
  unsigned request has no principal, so `aws:PrincipalOrgID` is absent and a condition on it
  denies all anonymous traffic. `Principal: "*"` with `aws:PrincipalOrgID` belongs to stage 2, and
  `aws:PrincipalType` not `Anonymous` to stage 3, once signing is universal. To keep every service
  in a network reachable only from named VPCs, including VPCs other owners associate later, set the
  network to `AWS_IAM` with a policy whose every `Allow` requires `vpc-lattice-svcs:SourceVpc`;
  association security groups cannot do this, because each VPC owner controls their own.
- **Service policy**: which principals or tags may call which paths with which methods. A
  read-only consumer is `RequestMethod: GET` on `{service_arn}/*`; a write path is a separate
  statement or a separate principal.
- **Tags over ARNs**: `aws:PrincipalTag/Team` and `aws:ResourceTag/Environment` avoid hard-coding
  role ARNs and service IDs across accounts.

**Constraints:**

- You MUST ground every condition key in the table; a misspelled key silently never matches and
  turns an `Allow` into a deny.
- You MUST scope `Deny` statements to specific principals or conditions; a broad `Deny` on the
  network policy blocks services the owner does not intend to touch.
- You SHOULD express least privilege as method and path conditions on the service policy, not as
  separate services.

## Staged rollout

Retrofitting auth onto a service consumers already call openly is much harder than starting
permissive and tightening. The staged path:

| Stage | Auth type | Policy | What it buys |
| --- | --- | --- | --- |
| 0 | `NONE` | none | Nothing; every client in every associated VPC can call |
| 1 | `AWS_IAM` | `Principal: "*"`, conditions on `SourceVpc`, `SourceVpcOwnerAccount`, `RequestMethod`, `RequestPath` — attributes unsigned traffic already carries | Explicit decisions and access logs immediately, with `resolvedUser` showing `Anonymous`; no consumer code change |
| 2 | `AWS_IAM` | Add principal-, org-, or tag-based statements as consumers ship SigV4 | Signed callers get identity-based access; anonymous callers still pass through stage-1 conditions |
| 3 | `AWS_IAM` | Add `aws:PrincipalType` `StringNotEquals` `Anonymous`; remove attribute-only allows | Zero trust: identity required for every request |

**Constraints:**

- You MUST design the rollout as stages with the access log as the gate between them; a one-step
  switch to stage 3 takes an outage for every consumer that has not shipped signing.
- You MUST tell the customer which consumers still show `resolvedUser: Anonymous` in the log
  before recommending stage 3.
- You SHOULD apply the network-level policy at stage 1 and per-service policies from stage 2, so
  the coarse boundary exists before fine rules.

## Client-side signing

Requests to an `AWS_IAM` service must be signed with SigV4 or SigV4A for the service name
`vpc-lattice-svcs`, with the header `x-amz-content-sha256: UNSIGNED-PAYLOAD` — VPC Lattice does not
support payload signing. Any request that carries a signature is authenticated; an invalid signature
fails. Unsigned requests are anonymous principals.

A signed test request from the AWS CLI's temporary credentials, without application code.
Credentials come from environment variables:

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://{service_fqdn}/{path} \
  --aws-sigv4 "aws:amz:{region}:vpc-lattice-svcs" \
  --user "$AWS_ACCESS_KEY_ID:$AWS_SECRET_ACCESS_KEY" \
  -H "x-amz-security-token: $AWS_SESSION_TOKEN" \
  -H "x-amz-content-sha256: UNSIGNED-PAYLOAD"
```

The `--user` value and the token header put the credentials on curl's command line, where other
users of the same host can read them from the process list while it runs, so run this test only
from a host nobody else uses and use a signing client from the list below for anything else.

Per-language guidance the consumer needs, all documented with examples: Python (`botocore` plus
`awscrt`, signer `crt.auth.CrtSigV4Auth` or `CrtSigV4AsymAuth`, with
`request.context["payload_signing_enabled"] = False` as well as the header), Java (SDK v2
`AwsV4HttpSigner` with `PAYLOAD_SIGNING_ENABLED` false), Node.js (`aws-crt`), Go (`smithy-go` sigv4
with unsigned payload), and Go gRPC (per-RPC credentials with the authority set without the port).
SigV4A signs for a region set (`*`) and is the choice for multi-Region callers. A custom signer
should sign only `host`, `content-type`, and `x-amz-*` headers, so headers the HTTP stack adds
after signing do not invalidate the signature. Credentials must be ephemeral role credentials
refreshed before each signing operation for long-running clients.

**Constraints:**

- You MUST deliver the signing requirement with the policy design, naming the service string,
  the unsigned-payload header, and the consumer's credential source.
- You MUST NOT propose long-lived access keys for signing; use instance profiles, task roles,
  Lambda execution roles, EKS Pod Identity, or assumed roles.

## Reading a 403

The access log is the only place the actual decision is recorded. Enable it on the service network
and service, then read three fields per denied request:

| Field | Meaning |
| --- | --- |
| `resolvedUser` | The authenticated ARN, `Anonymous` (unsigned), or `Unknown` |
| `authDeniedReason` | `Network` (service network policy), `Service` (service policy), or `Identity` (caller's identity policy) |
| `failureReason` | `ClientAccessDenied` for auth denies; other values point away from auth |

If the log shows no entry for the request, it never reached VPC Lattice: association security
groups, DNS, or the network path — not a policy.

**Constraints:**

- You MUST read `resolvedUser` before touching a policy: `Anonymous` means the client did not
  sign, and no policy edit fixes that.
- You MUST attribute the deny to the layer `authDeniedReason` names and change only that layer.

## Troubleshooting

### Every request returns 403 after enabling AWS_IAM

No policy is attached, or the auth type was flipped before the policy was attached. Attach the
policy now; in future, attach the policy first and flip the auth type second.

### Signed requests still return 403

`authDeniedReason` says which layer: `Identity` means the caller's role lacks
`vpc-lattice-svcs:Invoke`; `Network` or `Service` means that policy has no matching `Allow` or has
a matching `Deny`. Check the resource path suffix and the condition-key spelling. Without access
logs, check all three layers: both auth policies and the caller's identity policies
(`list-role-policies`, `list-attached-role-policies`, or `simulate-principal-policy` for
`vpc-lattice-svcs:Invoke`); a working caller's role is the template.

### resolvedUser is Anonymous for a client that "signs"

The signature is missing on the request that failed (often a redirect or a retry path that drops
headers), or `x-amz-content-sha256: UNSIGNED-PAYLOAD` is absent so the signature does not
validate. Fix the client; the policy is not the problem.

### A policy change had no effect

Policy propagation takes a few minutes, or the change landed on the wrong layer (network versus
service). Confirm with `get-auth-policy` on each and wait before re-testing.

### Enabling auth broke unrelated services

A broad `Deny` in the network policy, or `aws:PrincipalType` `Anonymous` excluded before every
consumer signed. Scope the `Deny`, return the network policy to stage 1 conditions, and re-stage.

### The customer designed an auth policy for a resource configuration

Auth policies do not apply to resource configurations. Route to the resources workflow: RAM share,
security groups, and resource access logs.

## Procedure

### Overview

This procedure collects the access requirement, designs the network and service policies and the
staged rollout, delivers the signing requirements, and provides an access-log-based verification
plan. It changes auth types or policies only when the customer explicitly asks for direct
execution, and then only policy-first.

### Parameters

**Required:**

- **principals**: Which roles, accounts, organizations, or tags may call which services, and any
  path or method restrictions per principal.
- **consumers**: The calling workloads, their credential source, and whether each already signs
  with SigV4.
- **current_state**: Auth type and policy on the service network and each service today, or
  read-only access to discover them.

**Optional:**

- **attributes**: Source VPCs, accounts, headers, or query strings that unsigned traffic already
  carries, for the stage-1 policy.
- **log_destination**: Where access logs go, or a decision to enable them as part of this work.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in plain access terms.
- You MUST offer read-only discovery of current auth types, policies, and log subscriptions when
  the customer cannot enumerate them.

### Steps

#### 1. Review the current state

```bash
aws vpc-lattice get-service-network --service-network-identifier {service_network_id} --query authType --region {region}
aws vpc-lattice get-auth-policy --resource-identifier {service_network_id} --region {region}
aws vpc-lattice get-service --service-identifier {service_id} --query authType --region {region}
aws vpc-lattice get-auth-policy --resource-identifier {service_id} --region {region}
aws vpc-lattice list-access-log-subscriptions --resource-identifier {service_id} --region {region}
```

#### 2. Design the policies and the rollout

Apply the policy design and staged rollout sections. Produce the network policy, each service
policy, and the stage each consumer is in.

#### 3. Deliver policy documents and signing requirements

Deliver the JSON documents, the stage plan with its log-based gates, and per-consumer signing
requirements as IaC and application requirements.

**Implementing the design.** Deliver the policy documents and the auth type through the
customer's IaC workflow, policy first. For a new service or service network, one apply creates the
resource with `AWS_IAM` and its auth policy together, and the association that publishes it MUST
depend on the auth policy so no consumer reaches the resource before the policy exists. For an
existing resource moving from `NONE` to `AWS_IAM`, apply in two steps: first the auth policy (it
sits inactive while the auth type is `NONE`), then the auth type change — never a single change set
that could flip the type before the policy exists. Enable access logging before either step so the
first denies are recorded.

| Component | CloudFormation | Terraform (hashicorp/aws) |
| --- | --- | --- |
| Auth policy (service network or service) | [`AWS::VpcLattice::AuthPolicy`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-authpolicy.html) | [`aws_vpclattice_auth_policy`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_auth_policy) |
| Auth type | `AuthType` property of [`AWS::VpcLattice::ServiceNetwork`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-servicenetwork.html) / [`AWS::VpcLattice::Service`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-service.html) | `auth_type` argument of [`aws_vpclattice_service_network`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service_network) / [`aws_vpclattice_service`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_service) |
| Access log subscription | [`AWS::VpcLattice::AccessLogSubscription`](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-vpclattice-accesslogsubscription.html) | [`aws_vpclattice_access_log_subscription`](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpclattice_access_log_subscription) |

Direct execution is the exception: it needs the customer's explicit confirmation per call, follows
the same policy-first order, and uses the [AWS CLI `vpc-lattice` commands](https://docs.aws.amazon.com/cli/latest/reference/vpc-lattice/).

#### 4. Provide the verification plan

Send one signed and one unsigned request from a consumer, then read the access log entries'
`resolvedUser`, `authDeniedReason`, and `responseCode`. Confirm each stage's expected mix before
recommending the next stage. The customer can also review the auth policy on the service's Access
tab in the Amazon VPC console.

### Example

#### Example input

```json
{
  "principals": "payments-api role may GET and POST /orders/*; reporting role may GET /orders/*; anything else denied; all callers in org o-example",
  "consumers": "payments-api on ECS signs already; reporting on EC2 does not sign yet",
  "current_state": "service network and service both NONE; no access logs",
  "log_destination": "encrypted CloudWatch log group"
}
```

#### Example output

```text
Access logs enabled on the network and the service. Stage 1: network and service to AWS_IAM with
a policy allowing Principal "*" under aws:PrincipalOrgID o-example, RequestMethod GET on
/orders/* from the reporting VPC (SourceVpc), and GET/POST on /orders/* for the payments-api role
ARN — attached in the same change as the auth type. Reporting shows resolvedUser Anonymous in the
log until it ships SigV4 (vpc-lattice-svcs, UNSIGNED-PAYLOAD, instance profile credentials);
then stage 2 replaces its SourceVpc statement with its role ARN, and stage 3 adds
aws:PrincipalType StringNotEquals Anonymous. Each stage gates on the log showing only expected
denies. Delivered as policy documents plus IaC and application requirements.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials; design and verification need
  `vpc-lattice:Get*` and `vpc-lattice:List*`; direct execution needs `vpc-lattice:PutAuthPolicy`,
  `vpc-lattice:UpdateService` or `UpdateServiceNetwork`, and the access-log actions on the named
  resources only.
- You MUST attach the policy before enabling `AWS_IAM`, never leave `AWS_IAM` without a policy,
  and never return a production service to `NONE` as a troubleshooting step.
- You MUST keep `Deny` statements scoped and every condition key exact; test policies against the
  access log before widening or narrowing them further.
- You SHOULD deliver access logs to an encrypted destination with a KMS key policy scoped by
  `aws:SourceArn` and `aws:SourceAccount`, retain them for the audit period the customer requires,
  and enable AWS CloudTrail so `PutAuthPolicy` and auth type changes are auditable.
- You SHOULD treat access log content as potentially sensitive: logs record the request path, and
  paths and query strings can carry identifiers or tokens, so restrict who can read the log
  destination as tightly as the service itself.

## Additional Resources

- [Control access to VPC Lattice services using auth policies (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/auth-policies.html)
- [SigV4 authenticated requests for Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/sigv4-authenticated-requests.html)
- [Control traffic using security groups (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/security-groups.html)
- [Access logs for VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/monitoring-access-logs.html)
- [Actions, resources, and condition keys for Amazon VPC Lattice Services (Service Authorization Reference)](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonvpclatticeservices.html)
- [Connectivity within AWS (AWS Networking Best Practices Guide)](https://aws.github.io/aws-networking-best-practices/connectivity/within-aws/)
