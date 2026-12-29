# Native RDF export (Neptune Database)

The `/export` endpoint writes a cluster's RDF data to Amazon S3 as N-Triples
(`ntriples`) or N-Quads (`nquads`). It exports RDF only; for property graph
data use the `neptune-export` tool or export Gremlin query results to S3 with
the `call()` step. Loading the data into Neptune Analytics and exporting from
there is an indirect alternative.

## Prerequisites

- Engine 1.4.6.0 or later. `exportFilter` (named graphs) needs 1.4.8.0 or later.
  Both minimums are from the
  [native export](https://docs.aws.amazon.com/neptune/latest/userguide/neptune-native-export.html)
  prerequisites. The
  [1.4.8.0 release notes](https://docs.aws.amazon.com/neptune/latest/userguide/engine-releases-1.4.8.0.html),
  however, announce native RDF export as a new feature, and no earlier release
  notes mention it, so recommend 1.4.8.0 or later; on 1.4.6.x-1.4.7.x, confirm
  `GET /export` responds before planning around it. Check the cluster with
  `aws neptune describe-db-clusters --db-cluster-identifier <id> --query 'DBClusters[0].EngineVersion'`.
- A provisioned writer. Export does not run on Neptune Serverless instances or
  on read replicas.
- An S3 bucket in the **same Region** as the cluster, and an S3 VPC endpoint
  in the cluster's VPC.
- An S3 access role, passed as `iamRoleArn`, that is associated with the
  cluster and grants `s3:ListBucket`, `s3:GetObject`, `s3:PutObject`,
  `s3:AbortMultipartUpload`, and `s3:GetBucketPublicAccessBlock` on the export
  bucket and prefix only. The bulk loader's read-only S3 role is not enough.
- With `kmsKeyIdentifier`, the same role also needs `kms:Encrypt`,
  `kms:Decrypt`, and `kms:GenerateDataKey` on that key.
- The caller needs `neptune-db:StartExportJob`, `GetExportJobStatus`,
  `ListExportJobs`, and `CancelExportJob` on the cluster resource
  (`arn:aws:neptune-db:<region>:<account-id>:<cluster-resource-id>/*`).

## Production impact

Export runs on the writer and uses its CPU and memory. While writes continue,
the export can capture an inconsistent view of the graph. Run it against a
clone of the production cluster with no read or write traffic. Throughput is
roughly 50,000 statements per second per vCPU, so plan on
`total_statements / (vCPUs * 50,000)` seconds.

- Only one export can run per cluster. A second request fails.
- An engine restart fails the export; it does not resume and must start over.
- Starting an export copies graph data out of Neptune, and it cannot be
  recalled from S3. The agent gives the request below but does not send it.
  The operator confirms the source cluster (a clone), and a destination
  bucket that is encrypted with the KMS key and owned by their account,
  before running it.
- Cancelling an export (`DELETE /export?exportId=...`) is refused, like
  `cancel-export-task`. The docs do not say what happens to files already
  written, so treat a cancel as possibly leaving partial output in S3.

## Request

Sign the request with SigV4 (`neptune-db`) when IAM auth is enabled.

```bash
awscurl --service neptune-db --region us-east-1 -X POST \
  -H "Content-Type: application/json" \
  https://<clone-endpoint>:8182/export \
  -d '{
    "destination": "s3://<bucket>/<prefix>/",
    "format": "nquads",
    "iamRoleArn": "arn:aws:iam::<account-id>:role/<neptune-export-role>",
    "region": "us-east-1",
    "compression": "gz",
    "kmsKeyIdentifier": "arn:aws:kms:us-east-1:<account-id>:key/<key-id>",
    "exportFilter": {"namedGraphUris": ["http://example.com/graph1"]}
  }'
```

- `destination`, `format`, `iamRoleArn`, and `region` are required. `region`
  must equal the cluster's Region.
- `exportFilter.namedGraphUris` takes up to 100 URIs and exports only those
  named graphs. Use `nquads` to keep the graph name in the output; N-Triples
  has no graph component.
- Check progress with `GET /export?exportId=<id>` and list exports with
  `GET /export`. Statuses: `EXPORT_NOT_STARTED`, `EXPORT_IN_PROGRESS`,
  `EXPORT_COMPLETED`, `EXPORT_CANCELLING`, `EXPORT_CANCELLED_BY_USER`,
  `EXPORT_S3_ERROR` (S3 access error), and `EXPORT_FAILED`. A role missing S3
  or KMS permissions can also be rejected up front with
  `AccessDeniedException`.
- Output lands under `<destination>/<export-id>/`: data files in `data/`, and
  `export_status.json` next to `data/`.
