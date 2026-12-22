# When to migrate from Supabase

These are the migration drivers behind intake question Q4 (`intake-catalog.md`). The text is carried over from the source migration guide's README. The platform claims below (certifications, connection limits, outage details, extension counts) are time-sensitive and were not re-verified when this skill was ported. Use them to understand why the user is migrating. Do not quote them to the user as current facts without confirming against Supabase and AWS documentation.

Supabase is a good starting point: fast setup, bundled auth, auto-generated APIs. Teams hit limits when their workload or requirements grow beyond what the platform supports:

- **Compliance requirements**: Supabase has SOC 2 and HIPAA (paid add-on), but no FedRAMP authorization or GovCloud support. Regulated industries (healthcare, fintech, government) often need certifications that require migrating to a dedicated cloud provider.
- **Connection limits**: Supabase's default compute tiers cap direct connections at 60 to 500 depending on plan. High-concurrency apps or Lambda-heavy workloads exhaust these quickly. Aurora scales independently from connection pool configuration.
- **Single-region only**: Supabase projects run in one region. A [February 2026 outage](https://www.supabase.com/blog/supabase-incident-on-february-12-2026) took down all services in us-east-2 for 3+ hours with no automatic failover. Aurora supports Multi-AZ failover (typically < 30 seconds) and Global Database for cross-region DR.
- **VPC isolation**: Supabase connects over the public internet. Workloads that require private network access (PCI scope reduction, internal tooling, zero-trust architectures) need a database inside a VPC.
- **Cost at production scale**: Supabase's per-project billing for compute, PITR, and read replicas (each inherits full primary disk) adds up. Aurora's Reserved Instances and shared cluster storage change the math at scale.
- **Operational control**: Supabase limits PostgreSQL parameter tuning, extension availability, and major version upgrade options. Aurora exposes 90+ extensions, full parameter group control, in-place minor and major upgrades, and blue/green upgrades with near-zero downtime.
- **AWS ecosystem integration**: If your stack is already on AWS (Lambda, ECS, Secrets Manager, CloudTrail), running the database outside AWS adds network egress costs and operational complexity. Aurora integrates natively with IAM, Secrets Manager, CloudWatch, and zero-ETL pipelines to Redshift.

If none of these apply (the workload is small, there are no strict security or compliance requirements, no long-term reliability requirement, no AWS dependency, and Supabase's developer experience is valuable), staying on Supabase is a reasonable choice.

Driver identifiers used in `preferences.json` (`business.drivers[]`): `compliance`, `connection_limits`, `single_region_ha`, `vpc_isolation`, `cost`, `operational_control`, `aws_integration`, `other`.
