# Decision Summary

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
| Target engine | Aurora Serverless v2 (PostgreSQL 17.6) | Aurora PostgreSQL, chosen by you over the RDS PostgreSQL recommendation for a database under 10 GB. This plan prices Aurora only. The workload is bursty, so Serverless v2 fits |
| App refactoring scope | SDK refactoring required | The application reads and writes through supabase-js in its server actions. No Auth, Storage, Realtime, or Edge Function calls were found |
| Connectivity method | Aurora Data API with OIDC | The app runs on Vercel and the plan tier is unknown. Free and Pro plans cannot reach a private Aurora endpoint, so the Data API keeps Aurora private and uses no static keys |
| Migration approach | Offline (pg_dump and pg_restore) | The database is 11 MB, brief downtime is accepted, and every table has a primary key. The source is IPv6-only and this machine has no IPv6 route, so the copy runs from an EC2 bastion with IPv6 or goes through the Supabase connection |
| DMS involvement | None | No replication is needed for an offline copy. Validation is offline: row counts and checksums |
| Instance sizing | Serverless v2, 0 to 2 ACU with automatic pause | Light and bursty load: 1 active connection of 60, no slow queries of note. A development database, so it pauses when idle and the maximum covers a small peak |
| RLS handling | Decision needed | Row-level security is disabled on all 8 public tables and no policies exist. Choose whether to enable it on Aurora with policies, or to move access behind the application layer |
| Cutover strategy | Maintenance window | Offline path. Stop writes, copy, switch the connection, verify |
| Rollback strategy | Basic fallback | Development database. Revert the connection setting and accept loss of any writes made after cutover |
| Cost estimation scope | Database only | No bundled Supabase feature is in use, so there are no replacement services to cost |
