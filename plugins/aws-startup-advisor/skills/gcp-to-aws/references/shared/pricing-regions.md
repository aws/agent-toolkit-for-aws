# Measured Region rows

> Loaded by the Estimate phase only when `$MIGRATION_DIR/region-rates.json` has `status` `measured` for the target Region (`design_constraints.target_region`), us-east-1 included. Rates for every other row are in `pricing-cache.md`.

`$MIGRATION_DIR/region-rates.json` holds the rates measured on the AWS Price List API for the target Region. `references/vendored/pricing/region-rates.md` writes it at the start of Estimate when the user signs in to AWS. Its `rates` object is keyed by the canonical pricing file's paths, and a measured rate is used as is, with no factor. A row under that file's `unresolved`, or absent from `rates`, is not measured: it takes the factor above. When the file is absent, is for another Region, or has `status` `declined` or `unavailable`, skip this section.

The rows below are the ones `pricing-cache.md` shares with the canonical pricing file. The measured value of a table row is the path's value (hourly rates as they are; a `$/month` column is that rate × 730):

| Table in `pricing-cache.md` | Row | Key in `rates` |
| ------------------ | --- | --------------------------- |
| Fargate | Per vCPU-hour and per GB memory-hour, x86 and ARM64 | `fargate.per_vcpu_hour`, `fargate.per_gb_mem_hour`, `fargate.per_vcpu_hour_arm64`, `fargate.per_gb_mem_hour_arm64` |
| Lambda | Per request; per GB-second, x86 and arm64, first 6B and over 6B | `lambda.per_request`, `lambda.per_gb_second_x86_first_6b`, `lambda.per_gb_second_x86_over_6b`, `lambda.per_gb_second_arm64_first_6b`, `lambda.per_gb_second_arm64_over_6b` |
| EKS | Cluster fee per month | `eks.control_plane_monthly` |
| EC2 (x86 and Graviton) | An instance row, by its name | `ec2.instances.<instance>` |
| Aurora PostgreSQL | An instance row, by its name | `aurora_postgresql.instances.<instance>` |
| RDS PostgreSQL (Multi-AZ) | An instance row, by its name | `rds_postgresql.instances.<instance>` |
| ElastiCache Valkey | A node row, by its name | `elasticache.nodes.<node>` |
| Application Load Balancer | Monthly fixed; per LCU-hour | `alb.monthly_fixed`, `alb.per_lcu_hour` |
| Network Load Balancer | Monthly fixed; per LCU-hour | `nlb.monthly_fixed`, `nlb.per_lcu_hour` |
| NAT Gateway | Monthly fixed (the per-GB rate is a line factor) | `nat_gateway.monthly_fixed` |
| CloudWatch | Log ingestion per GB; log storage per GB-month; custom metric; standard alarm | `cloudwatch.log_ingestion_per_gb`, `cloudwatch.log_storage_per_gb_month`, `cloudwatch.custom_metric_month`, `cloudwatch.standard_alarm_month` |
| SQS, SNS | Standard and FIFO per million requests; per million publishes | `sqs.standard_per_million_requests`, `sqs.fifo_per_million_requests`, `sns.per_million_publishes` |

Not measured, so they keep the family factor or stay at us-east-1 per `pricing-cache.md` § Target-Region factors: RDS MySQL, Aurora MySQL, Aurora Serverless v2, DynamoDB, Elastic Beanstalk, EBS and S3 (line factors), X-Ray, Secrets Manager, VPC, Route 53, CloudFront, WAF, EventBridge, Redshift Serverless, Athena, SageMaker, the Security Baseline rows, and any instance row `region-rates.json` lists under `unresolved`. Record `region_factor.measured_rows` (the count of rows priced from the file) and `rows_at_basis` (rows left at us-east-1); for a us-east-1 target record `pricing_source.live_check` instead (`estimate-infra.md` § Target-Region pricing) and no `rows_at_basis`.
