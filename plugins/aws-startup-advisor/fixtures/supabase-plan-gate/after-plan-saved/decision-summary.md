# Decision summary

Full Path, 4.2 GB source database, near-zero downtime required. Hybrid migration path.

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
| Target engine | Aurora Serverless v2 | Load varies through the day, and Serverless v2 follows it without a commitment. Aurora gives Multi-AZ storage replication and a faster failover than a standard PostgreSQL instance. |
| App refactoring scope | SDK refactoring required | The Next.js app reads and writes through the Supabase SDK. Switching to a direct PostgreSQL driver is needed because Aurora does not expose the Supabase API layer. |
| Connectivity method | Aurora Data API | The app runs on Vercel, outside the VPC. The Data API with OIDC keeps Aurora private and avoids static AWS keys. |
| Migration approach | Hybrid | Two tables have no primary key, so native replication cannot carry them. Tables with primary keys use native replication and the rest use DMS. |
| DMS involvement | Specific tables | DMS covers only the two tables without a primary key. Native replication handles the remaining 40 tables. |
| Instance sizing | Serverless v2 (0.5 to 4 ACU) | Fourteen active connections and a 22 percent average CPU fit a low ACU range. The ceiling leaves headroom for peak traffic. |
| RLS handling | Keep on Aurora | Twelve tables use row-level security. Eight policies call Supabase auth functions and are rewritten to read a session setting instead. |
| Cutover strategy | Rolling deployment | Near-zero downtime is required. The app switches to Aurora through a staged deployment after data is validated. |
| Rollback strategy | Fall forward | A reverse stream keeps the old database in step after cutover, so the app can return to it without losing writes. |
| Cost estimation scope | Database + replacement services | Auth and Storage are in use and are moving to AWS services, so their cost is part of the comparison. |
