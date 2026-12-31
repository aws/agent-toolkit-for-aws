# Connecting AI Agents and MCP Servers with Amazon VPC Lattice

## Overview

Domain expertise for giving AI agents private, identity-gated access to tools and data that live
in isolated VPCs and other accounts, without weakening the isolation or building IP-level plumbing
between networks. The first decision is who runs the agent, because it selects the Amazon VPC
Lattice construct family and with it the security model: agents the customer runs call tools
through VPC Lattice services with SigV4 signing and method-scoped auth policies; managed agent
platforms — Amazon Bedrock AgentCore Gateway and AgentCore Identity — reach private Model Context
Protocol (MCP) servers, REST APIs, and identity providers through VPC Lattice resource
configurations, where auth policies do not apply.

The deliverable is the design — service network and sharing across the agent and data accounts,
the auth policy or the platform authorization that replaces it, signing and credential-refresh
requirements, the target's TLS and DNS prerequisites, and access logging — as IaC resource
requirements the customer applies through their own workflow, plus a verification plan. Service
network layout comes from the design workflow, publishing the tool as a service from the expose
workflow, and auth policy craft from the auth workflow; AgentCore gateway, target, and OAuth
configuration belongs to Amazon Bedrock AgentCore.

Follow the [shared execution model and Regional scope rules](../SKILL.md). Use read-only calls for
discovery and verification; create resources only when the customer explicitly asks for direct
execution after the design is agreed.

## Table of Contents

- Overview
- Who runs the agent decides the construct family
- Agents you run: services with method-scoped auth
- Managed agent platforms: resource configurations
- AI gateways in the path
- Preconditions that fail without a Lattice-side error
- Where identity is enforced, and what the customer can see
- Troubleshooting
- Procedure
- Security Considerations
- Additional Resources

## Who runs the agent decides the construct family

| Caller | Construct family | Identity enforcement | Cross-account |
| --- | --- | --- | --- |
| An agent or MCP client the customer runs (Strands Agents or custom code on EKS, ECS, Lambda) calling a tool or data API | VPC Lattice **service** published by the tool owner | Lattice auth policy (principal, method, path) plus SigV4 from the workload's IAM role | RAM share of the service network; VPC association from the agent VPC |
| Amazon Bedrock AgentCore Gateway (MCP or OpenAPI target) or AgentCore Identity (private OAuth provider) reaching a private endpoint | VPC Lattice **resource configuration** behind a resource gateway in the customer's VPC | The platform's inbound and outbound authorization; Lattice auth policies do not apply | Only with self-managed Lattice resources shared through RAM |

Both families can coexist: an agent on EKS may call a data API through a service while AgentCore
Gateway reaches the same team's MCP server through a resource configuration. An agent on Amazon
Bedrock AgentCore Runtime in VPC mode has its network interfaces in the customer's VPC and joins
like any workload there (VPC association or service network endpoint); in public mode it uses no
VPC Lattice and calls AgentCore Gateway directly with its IAM role.

**Constraints:**

- You MUST establish who runs the agent before any design; the two families have opposite
  answers to "where is identity enforced" and "can it cross accounts".
- You MUST route network-level alternatives away: peering exposes the whole agent VPC to the data
  network, Transit Gateway routes without application-layer authentication, and PrivateLink needs
  a load balancer and an endpoint per data source.

## Agents you run: services with method-scoped auth

The tool or data API is published as a VPC Lattice service (expose workflow) in a service network
shared to the agent's account; the agent's VPC is associated; the data VPC keeps no internet path.
The auth policy is where the agent's permissions become enforceable at the network layer:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {"AWS": "arn:aws:iam::{agent_account_id}:role/{agent_role_name}"},
      "Action": "vpc-lattice-svcs:Invoke",
      "Resource": "arn:aws:vpc-lattice:{region}:{data_account_id}:service/{service_id}/*",
      "Condition": {
        "StringEquals": {"vpc-lattice-svcs:RequestMethod": "GET"},
        "StringLike": {"vpc-lattice-svcs:RequestPath": ["/Patient/*", "/Observation/*"]}
      }
    }
  ]
}
```

A read-only agent is allowed `GET` on the paths it needs and nothing else; a separate writing agent
gets its own principal and a `POST` statement on its own paths. Whatever the agent's code attempts,
`POST`, `PUT`, and `DELETE` from the read-only role are denied before the request reaches the
backend, and every decision lands in the access log with the calling principal. An MCP server is
allowed or denied as a whole: MCP sends every tool call as a `POST` to one path, so `RequestMethod`
and `RequestPath` cannot tell tools apart, and per-tool control lives in the MCP server or an AI
gateway in front of it.

The agent (or the MCP server it calls, which then calls the data API) signs every request for the
`vpc-lattice-svcs` service with SigV4 using its workload role — EKS Pod Identity or IAM Roles for
Service Accounts, the ECS task role, or the Lambda execution role — and sends
`x-amz-content-sha256: UNSIGNED-PAYLOAD`. Long-running agent sessions must fetch fresh credentials
before each signing operation; cached credentials expire mid-session.

**Constraints:**

- You MUST design the auth policy with the connectivity, scoping `RequestMethod` and `RequestPath`
  per agent principal; connectivity without the policy is the peering problem restated.
- You MUST specify the signing requirement (service string, unsigned-payload header, credential
  source, refresh before each request) as an application requirement for the agent team.
- You MUST NOT create a service, or a network that carries services, with auth type `NONE` as a
  shortcut; the default is `NONE` and it passes traffic unauthenticated. A network that holds only
  resource associations stays `NONE`, because its auth policy does not apply to resource
  configurations.

## Managed agent platforms: resource configurations

AgentCore reaches a private target by associating a VPC Lattice resource configuration with the
AgentCore service network. Two modes:

| Mode | Who creates the resource gateway and configuration | Lattice IAM needed | Cross-account | Visibility | Cost |
| --- | --- | --- | --- | --- | --- |
| Managed VPC resources | AgentCore, through a service-linked role, from the VPC, subnets, and security groups the customer provides | None (only Amazon EC2 permissions and `iam:CreateServiceLinkedRole`) | Not supported | Only the resource gateway (an elastic network interface, or ENI) is visible; the resource configuration lives in the AgentCore service account | See pricing |
| Self-managed Lattice resources | The customer, then passes the resource configuration identifier | `vpc-lattice:CreateResourceGateway`, `CreateResourceConfiguration`, `CreateServiceNetworkResourceAssociation`, `GetResourceConfiguration`, `AssociateViaAWSService` | Supported: the resource owner shares the configuration to the gateway owner account through RAM | Full: gateways, configurations, associations, connected domains; removing a configuration from the share, or deleting it, cuts the gateway off from that backend alone | See pricing |

The `routingDomain` option (managed mode only) routes through an intermediate — a VPC endpoint for
a private API Gateway, an internal ALB or NLB — while the platform sends the real target domain as
the TLS Server Name Indication (SNI). In self-managed mode the resource configuration's DNS
resource is the intermediate itself (for example the internal ALB DNS name), and the target URL
carries the certificate hostname, which needs no DNS record.
It consolidates many targets behind one resource configuration and is also the workaround for
private-CA certificates: an internal ALB with a public ACM certificate terminates TLS, rewrites the
`Host` header, and forwards to the private backend.

**Constraints:**

- You MUST select the mode from the account layout: any target in a different account than the
  AgentCore gateway requires self-managed mode and a RAM share accepted before the target is
  created.
- You MUST state that auth policies do not apply on this path and that identity control is the
  platform's inbound and outbound authorization (Amazon Bedrock AgentCore's workflow).
- You MUST size the self-managed resource gateway as the resources workflow describes; when the
  gateway is also attached to other service networks, its `ipv4AddressesPerEni` and port range bound
  concurrency, and released ports wait out a reuse cooldown.

## AI gateways in the path

When the customer runs an AI gateway between agents and backends, VPC Lattice connects both hops;
the gateway's own per-agent, per-tool, and per-model decisions are its configuration.

**Self-hosted gateway (a VPC Lattice service).** Agents reach the gateway through the service
network their VPCs join. The backends and the model endpoint sit in a service network that only the
gateway VPC joins, or in the same network with backend policies that allow only the gateway. Each
resource configuration, such as a centralized model endpoint, is associated only with the network
whose callers need it, so agents cannot bypass the gateway. A gateway that signs for
`vpc-lattice-svcs` with an unsigned payload is named by its role in the backends' policies; one that
cannot is allowed by `vpc-lattice-svcs:SourceVpc` = the gateway VPC in the network and service
policies, and that network cannot require authentication. Either way the backends see the gateway,
not the agent behind it. A gateway whose server-side request forgery (SSRF) protection blocks
link-local destinations must allowlist the backend hostnames explicitly, because VPC Lattice names
resolve to `169.254.171.x`.

**Amazon Bedrock AgentCore Gateway (callers in VPCs).** The
`com.amazonaws.{region}.bedrock-agentcore.gateway` interface endpoint is published as a VPC
resource: one `SINGLE` domain-name resource configuration per gateway with custom domain
`{gateway_id}.gateway.bedrock-agentcore.{region}.amazonaws.com`, because the endpoint's private
DNS is a wildcard and a resource configuration holds one custom domain. VPC callers then use the
same URL as callers outside a VPC. This path carries TCP only: the VPCs connected to the network
reach the gateway, the VPC association security group decides which workloads in them can, and
identity is the gateway's inbound authorization (for example IAM `bedrock-agentcore:InvokeGateway`).
Callers in other accounts can be shared that resource configuration alone instead of the whole
service network.

## Preconditions that fail without a Lattice-side error

| Precondition | Failure if missing | Remedy |
| --- | --- | --- |
| The target presents a publicly trusted TLS certificate whose Subject Alternative Name (SAN) matches the target domain | TLS handshake fails; the platform reports a TLS error, Lattice reports nothing | Internal ALB with a public ACM certificate as `routingDomain` with a `Host` header rewrite, or a public certificate on the target |
| Cross-account target uses self-managed mode with an accepted RAM share | "Resource configuration not found" | Share from the resource owner, accept in the gateway owner account, then create the target |
| A private-endpoint target does not use `NO_AUTH` inbound authorization (unless an interceptor is configured) | Target creation is refused | Configure inbound authorization on the AgentCore gateway |
| DNS TTLs on the target domain are short enough for rolling deployments | Stale IP after a deployment; VPC Lattice routes by IP | Lower TTLs or front the target with a stable intermediate |
| Security groups on the resource gateway allow outbound to the target port; the target's group allows inbound from the gateway | Connection error on tool invocation | Add the rules |
| A private hostname resolves only inside the VPC and the gateway uses `IN_VPC` resolution | Name never resolves through Lattice | Create the gateway with `IN_VPC` (immutable; not compatible with ARN configurations) |

**Constraints:**

- You MUST validate certificate trust, account layout, inbound authorization, DNS TTL, and
  security groups before anything is created; none of these surface as a VPC Lattice error.
- You MUST monitor the target's `status` and `statusReasons` after creation (`CREATING`, `READY`,
  `FAILED`) and treat `FAILED` as a precondition miss, not a Lattice fault.

## Where identity is enforced, and what the customer can see

| Question | Services path | Resource configurations path |
| --- | --- | --- |
| Where is the agent's identity checked? | VPC Lattice auth policy on the network and service, plus the caller's IAM policy | AgentCore inbound (JSON Web Token (JWT) or IAM) and outbound (OAuth, API key, IAM) authorization; not in Lattice |
| Can the agent's HTTP methods be restricted at the network layer? | Yes, `RequestMethod` and `RequestPath` conditions | No; restrict in the platform or the target |
| What does an unsigned request get? | 403, `resolvedUser: Anonymous` in the access log | Not applicable; the platform signs or authenticates by its own configuration |
| What does the customer see in the VPC Lattice console? | Service network, service, associations, policies, access logs | Self-managed: everything. Managed: only the resource gateway ENI; configurations and the association are in the AgentCore service account |
| Where is the audit trail? | VPC Lattice access logs (principal, method, path, status) | Resource access logs on self-managed configurations (source VPC, IPs, configuration; no caller principal); the platform's own logs in managed mode |

Agent calls to AWS service endpoints centralized as resource configurations follow the resource
column too: TCP connections with no auth policy and no principal in the resource access log, so
IAM and the endpoint policy are the identity control.

**Constraints:**

- You MUST name the construct family in use and state each row for it before the customer designs
  controls; carrying the service model's method restriction into the resource path, or expecting
  console visibility in managed mode, is the recurring error.
- You MUST tell the customer that in managed mode the VPC Lattice console cannot show the
  connection, and point them to the platform's `GetGatewayTarget` output for the managed resources.

## Troubleshooting

### The agent gets 403 on every call

Unsigned requests (`resolvedUser: Anonymous`), or the auth policy lacks an `Allow` for the agent's
role, method, or path. Read the access log's `authDeniedReason` (auth workflow). No policy change
fixes an unsigned client.

### The agent works for minutes, then fails mid-session

Cached credentials expired. Fetch fresh role credentials before each signing operation; do not cache
across requests.

### MCP or A2A streams drop, or pooled connections fail after idle

Connections to a service end at the 10-minute maximum connection lifetime, so MCP and A2A
server-sent-event streams must reconnect; idle ones close after the service's idle timeout (default
60 seconds, 60–600), which HTTP or application keepalives extend. Connections to a resource, such as
an SDK's pooled connection to a centralized model endpoint, close after 350 seconds idle; enable TCP
keepalives below that.

### AgentCore target creation fails or stays FAILED

Read `statusReasons`: missing `iam:CreateServiceLinkedRole` or Lattice permissions; a
cross-account target without self-managed mode and an accepted share; or an invalid resource
configuration identifier.

### Tool invocations fail with a TLS error

The target's certificate is from a private CA or its SAN does not match the target domain. Front
it with an internal ALB carrying a public ACM certificate and use the ALB as `routingDomain`.

### Tool invocations fail with a connection error after the target is READY

Resource gateway or target security groups block the port, or the target is not reachable from the
chosen subnets. Fix the rules; verify the target is listening.

### The customer cannot find the resource configuration in their console

Managed mode: it lives in the AgentCore service account by design. Switch to self-managed mode if
governance requires visibility; otherwise read `privateEndpointManagedResources` from the target.

### A read-only agent managed to write

It reached the tool through a resource configuration, where auth policies and method restrictions
do not apply; or the writing path was allowed by a broad statement. Move method-level restriction
to a service with a scoped policy, or enforce it in the platform and the target.

## Procedure

### Overview

This procedure establishes who runs the agent, selects the construct family and mode, designs the
connectivity and identity controls, validates the silent preconditions, and delivers IaC and
application requirements with a verification plan. It creates nothing unless the customer
explicitly asks for direct execution.

### Parameters

**Required:**

- **agent**: Who runs it — customer workload (compute and IAM role) or a managed platform (which
  AgentCore capability) — and in which account and VPC.
- **targets**: Each tool, MCP server, API, or identity provider: account, VPC, protocol, port,
  domain name or IP, and certificate issuer.
- **permissions**: What each agent may do — read, write, which paths — and who owns the target.

**Optional:**

- **service_network**: The network and sharing (from the design workflow) for the services path.
- **intermediates**: Existing internal ALBs, NLBs, or VPC endpoints usable as `routingDomain`.

**Constraints for parameter acquisition:**

- You MUST ask for all required parameters in one prompt, in agent terms, and ask the certificate
  issuer and account-layout questions explicitly because they decide mode and remedies.
- You MUST offer read-only discovery of the target's VPC, subnets, security groups, and existing
  Lattice resources when the customer cannot enumerate them.

### Steps

#### 1. Review the environment

```bash
aws vpc-lattice list-service-networks --region {region}
aws vpc-lattice list-resource-gateways --region {region}
aws ec2 describe-security-groups --group-ids {target_security_group_id} --region {region}
aws acm list-certificates --region {region}
```

#### 2. Select the family and mode, and validate preconditions

Apply the who-runs-the-agent table, then the managed-versus-self-managed table, then the
preconditions table. Record every miss with its remedy.

#### 3. Deliver the design

Services path: hand the tool to the expose workflow, the policy to the auth workflow, and deliver
the method- and path-scoped statements per agent principal plus the signing requirement.
Resource path: deliver the resource gateway and configuration (resources workflow), the RAM share
for cross-account, the `routingDomain` and certificate remedy if needed, and the platform-side
requirements to hand to Amazon Bedrock AgentCore. If — and only if — the customer explicitly asks
for direct execution on the Lattice side, confirm each call (the expose, auth, and resources
workflows carry the commands).

#### 4. Provide the verification plan

Services path: from the agent's VPC the service FQDN resolves to `169.254.171.x`; a signed test
request returns 200 and an unsigned one 403. Credentials come from environment variables:

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://{service_fqdn}/{path} \
  --aws-sigv4 "aws:amz:{region}:vpc-lattice-svcs" \
  --user "$AWS_ACCESS_KEY_ID:$AWS_SECRET_ACCESS_KEY" \
  -H "x-amz-security-token: $AWS_SESSION_TOKEN" \
  -H "x-amz-content-sha256: UNSIGNED-PAYLOAD"
```

The `--user` value and the token header put the credentials on curl's command line, where other
users of the same host can read them from the process list while it runs, so run this test only
from a host nobody else uses.

Then read the access log for `callerPrincipal`, `requestMethod`, `requestPath`, and `responseCode`.
Resource path: the target's `status` is `READY`; a tool invocation succeeds; in self-managed mode
the association is visible with `get-service-network-resource-association`. Say plainly that in
managed mode only the platform's own status and logs are visible.

### Example

#### Example input

```json
{
  "agent": "clinical assistant on EKS in account A (pod role ClinicalAgentRole), plus an AgentCore Gateway in account A",
  "targets": "FHIR API in an isolated VPC in account B, HTTPS 443, public ACM certificate; an MCP server in account C, private-CA certificate",
  "permissions": "the assistant reads /Patient/* and /Observation/* only; the AgentCore gateway may call every MCP tool"
}
```

#### Example output

```text
FHIR API: services path. Account B publishes it as an AWS_IAM service in a service network shared
to account A (OU-level RAM share); account A associates the EKS VPC. Service auth policy allows
ClinicalAgentRole GET on /Patient/* and /Observation/* only; every other method and path is
implicitly denied and logged with the principal. The MCP server pod signs for vpc-lattice-svcs
with the pod role, UNSIGNED-PAYLOAD header, fresh credentials per request. MCP server in account
C: resource path, self-managed mode (cross-account rules out managed); account C creates the
resource gateway and a domain-name resource configuration, shares it to account A, and account A
creates the AgentCore target with the configuration identifier — after fronting the private-CA
backend with an internal ALB carrying a public ACM certificate as routingDomain. Auth policies do
not apply on that path; identity control is the gateway's inbound JWT authorizer and outbound
OAuth, configured in AgentCore. Delivered as IaC and application requirements with both
verification plans.
```

## Security Considerations

- You MUST use ephemeral, least-privilege credentials for the agent (workload roles refreshed per
  request, never access keys in the agent) and for design and verification (`vpc-lattice:Get*` /
  `List*`, `acm:ListCertificates`, Amazon EC2 `Describe*`).
- You MUST scope agent auth policies to the methods and paths each agent principal needs and keep
  reading and writing agents on separate principals; the network-layer method restriction is the
  control that survives an agent behaving unexpectedly.
- You MUST keep the data VPC's isolation posture unchanged — no internet gateway, NAT, or route to
  the agent VPC is required for either family — and treat any proposal to add one as a regression.
- You SHOULD enable access logs on the service network and service (services path) and resource
  access logs on self-managed configurations (resource path) to encrypted destinations retained for
  the audit period, and confirm any regulated data handling (for example a Business Associate
  Agreement for protected health information) with the customer's compliance owner before
  processing.
- You SHOULD treat access log content as potentially sensitive: logs record the request path, and
  agent tool paths and query strings (for example patient or record identifiers) can carry
  regulated data, so restrict who can read the log destination accordingly.

## Additional Resources

- [Zero-trust networking for agentic AI with Amazon VPC Lattice (AWS Networking & Content Delivery Blog)](https://aws.amazon.com/blogs/networking-and-content-delivery/zero-trust-networking-for-agentic-ai-with-amazon-vpc-lattice/)
- [Connect to private resources in your VPC using VPC Lattice (Amazon Bedrock AgentCore Developer Guide)](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/vpc-egress-private-endpoints.html)
- [Configure AgentCore Gateway VPC egress for gateway targets (Amazon Bedrock AgentCore Developer Guide)](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-vpc-egress.html)
- [Connecting to privately hosted tools (AWS DevOps Agent User Guide)](https://docs.aws.amazon.com/devopsagent/latest/userguide/configuring-integrations-and-knowledge-connecting-to-privately-hosted-tools.html)
- [Control access to VPC Lattice services using auth policies (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/auth-policies.html)
- [SigV4 authenticated requests for Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/sigv4-authenticated-requests.html)
- [Resource configurations for VPC resources (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/resource-configuration.html)
- [Access logs for VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/monitoring-access-logs.html)
- [Quotas for Amazon VPC Lattice (VPC Lattice User Guide)](https://docs.aws.amazon.com/vpc-lattice/latest/ug/quotas.html)
- [Use interface VPC endpoints with Amazon Bedrock AgentCore (Amazon Bedrock AgentCore Developer Guide)](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/vpc-interface-endpoints.html)
