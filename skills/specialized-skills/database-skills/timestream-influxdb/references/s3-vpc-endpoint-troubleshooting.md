# S3 VPC Endpoint Troubleshooting (InfluxDB 3)

## Problem

Before diagnosing S3 connectivity, verify the [private-cluster S3
prerequisites](https://docs.aws.amazon.com/timestream/latest/developerguide/s3-vpc-endpoint-private-clusters.html).
For an existing resource, read `publiclyAccessible` from `GetDbCluster`; inspect
the Create and Update API models before asserting whether public access
is available or mutable.

When the documentation requires an S3 VPC endpoint, inspect the
endpoint's type, state, service name, policy, VPC ownership, and
`RouteTableIds`, plus every selected subnet's effective route table. Do not
infer compliance from an internet-gateway route alone.

The endpoint policy must grant the S3 access the cluster needs; the
documentation's example policy allows full access through the endpoint. A
policy restricted to the customer's own buckets can block cluster operations.

## Symptoms

- Instance fails to start or becomes unhealthy after provisioning
- "S3 endpoint does not exist" errors in logs
- Write failures with no clear error message

## Fix

When the prerequisites require a gateway endpoint, use the
documented VPC and account placement and service name. For example:

```bash
aws ec2 create-vpc-endpoint \
  --vpc-id <vpc-id> \
  --service-name com.amazonaws.<region>.s3 \
  --route-table-ids <route-table-id> \
  --vpc-endpoint-type Gateway
```

When an existing endpoint's policy is too restrictive, apply the policy from the
prerequisites page. Merge it with the network team's statements only if the
result still grants the access the documentation requires:

```bash
aws ec2 modify-vpc-endpoint \
  --vpc-endpoint-id <endpoint-id> \
  --policy-document file://<endpoint-policy.json>
```

## Important Notes

- Shared VPCs are not currently supported for InfluxDB 3. Confirm the current statement in the prerequisites before advising on shared-subnet or cross-account designs
- Prefer an S3 endpoint in a VPC that hosts only Timestream for InfluxDB private databases, so a permissive endpoint policy does not widen S3 access for other workloads
- When the prerequisites require route-table associations, inspect the effective route table for every selected subnet, including inheritance from the VPC's main route table
- Read `publiclyAccessible` from the resource and verify endpoint requirements instead of treating a `0.0.0.0/0` internet-gateway route as proof
- Verify the affected engine variants before applying this runbook
- Verify with: `aws ec2 describe-vpc-endpoints --filters Name=vpc-id,Values=<vpc-id>`
