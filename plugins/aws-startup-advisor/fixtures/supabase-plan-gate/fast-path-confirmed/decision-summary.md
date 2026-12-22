# Decision summary

Fast Path, 0.4 GB source database, brief downtime accepted. Offline migration path.

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
| Target engine | Aurora Serverless v2 | The database is small and lightly used, so capacity can scale down when idle. Aurora also provides Multi-AZ storage replication. |
| App refactoring scope | Connection string only | The Express service already uses the pg driver with a connection string. Only the host and credentials change. |
| Connectivity method | Direct VPC | The service runs on ECS Fargate inside the VPC, so it reaches Aurora over private subnets. |
| Migration approach | Offline | The database is under 1 GB and brief downtime is acceptable, so a dump and restore is the simplest path. |
| DMS involvement | None | An offline dump and restore needs no replication task. |
| Instance sizing | Serverless v2 (0.5 to 2 ACU) | Three active connections fit the lowest capacity range. The ceiling covers occasional bursts. |
| RLS handling | N/A | No tables use row-level security. |
| Cutover strategy | Maintenance window | Writes stop, the dump is restored, the service is repointed, and traffic resumes. |
| Rollback strategy | Basic fallback | The original database stays untouched, so the service can point back to it if validation fails. |
| Cost estimation scope | Database only | No Supabase platform features are in use, so no replacement services are needed. |
