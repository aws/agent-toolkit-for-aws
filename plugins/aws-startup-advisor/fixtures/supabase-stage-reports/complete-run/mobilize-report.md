# Supabase to Aurora PostgreSQL Mobilize Report

## Summary

Verdict: **Ready for Migrate**

Target, schema and connectivity verified

Table: Report details

| Field | Value |
| --- | --- |
| Project | example-project |
| Run ID | 0512-1030 |
| Phase | Mobilize |
| Generated at | 2026-05-12T11:00:00Z |
| Recorded times | When each result was written to the results file |
| Verdict | Ready for Migrate |
| Open items | 1 |

Table: Evidence by status

| Status | Rows |
| --- | --- |
| verified | 13 |
| not verified live | 0 |
| not checked | 0 |
| failed | 0 |

Next step: Migrate is next.

## Decisions

Table: Network consent (Decision 0)

| Decision | Summary | Evidence |
| --- | --- | --- |
| Network consent | Allow the migration to reach the source over IPv6 and the target over private networking | verified · Source: `user confirmation in chat` · Recorded 2026-05-12T10:40:00Z |

Table: Target database

| Setting | Value |
| --- | --- |
| Engine | aurora-postgresql |
| Engine version | 15.10 |
| Region | us-east-1 |
| Capacity model | Serverless v2 |
| Minimum ACU | 0.5 |
| Maximum ACU | 4 |
| Automatic pause | yes |
| Pause after (seconds) | 300 |
| Instance class | db.serverless |
| Data API | yes |
| Encrypted | yes |
| Backup retention (days) | 7 |
| Admin credentials | Managed in Secrets Manager |
| Subnet group | example-private-subnets |
| VPC | vpc-example |
| Network type | DUAL |
| Parameter group | example-parameter-group |

Table: Extension decisions

| Extension | Label | Label source | Decision | Note |
| --- | --- | --- | --- | --- |
| pgcrypto | Compatible | Aurora documentation | keep | Listed in the Aurora documentation |
| pg_trgm | Compatible | Fixed list | keep | On the skill fixed list |
| pg_stat_statements | Compatible | Target cluster | keep | Checked on the target cluster |

Table: Extension check

| Setting | Value |
| --- | --- |
| Extensions listed by the cluster | 97 |
| Installed on the cluster | plpgsql |
| Evidence | verified · Source: `pg_available_extensions query on the cluster` · Recorded 2026-05-12T11:00:00Z · Seven of the listed extensions are available; the others are not offered by Aurora |

Table: Replication method

| Setting | Value |
| --- | --- |
| Method | Online (DMS) |
| Reason | Online DMS selected to keep the write stop short |
| DMS schema method | B |
| DMS plugin | test_decoding |
| DMS target prep mode | DO_NOTHING |
| DMS fk bypass | after_connect_script |
| DMS reason: Schema method | The schema is created first with pg_dump so foreign keys, indexes and defaults exist before DMS loads data. |
| DMS reason: Plugin | test_decoding is built in on Supabase and needs no extension install. |
| DMS reason: Target prep mode | The tables already exist, so DMS must not drop or truncate them. |
| DMS reason: Fk bypass | 31 foreign keys exist, so the target endpoint runs session_replication_role = replica to let tables load in any order. |

## Resources created

Costs are estimated monthly figures in US dollars, not billed amounts.

Table: Resources created, with estimated monthly cost

| Type | Name | Purpose | State | Estimated monthly cost (USD) | Cost basis | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| aurora-cluster | example-cluster | Migration target | Created | $43.20 | 0.5 ACU minimum, always on | verified · Source: `aws rds describe-db-clusters` · Recorded 2026-05-12T10:55:00Z |
| security-group | example-target-sg | Allow the check host to reach the target | Created | $0 | No charge | verified · Source: `aws ec2 describe-security-groups` · Recorded 2026-05-12T10:50:00Z |
| dms-replication-instance | example-dms-instance | Runs the replication task | Created | $12.50 | Smallest instance class, on for the migration only | verified · Source: `aws dms describe-replication-instances` · Recorded 2026-05-12T10:56:00Z |
| dms-endpoint | example-source-endpoint | Source connection | Created | Not recorded | No separate charge | verified · Source: `aws dms describe-endpoints` · Recorded 2026-05-12T10:57:00Z |

Table: Total of the resources with a recorded cost

| Measure | Estimated monthly cost (USD) |
| --- | --- |
| Resources with a recorded cost (3 of 4) | $55.70 |

Table: How to delete each resource

| Resource | ARN | Delete command |
| --- | --- | --- |
| example-cluster | `arn:aws:rds:us-east-1:111122223333:cluster:example-cluster` | `aws rds delete-db-cluster --db-cluster-identifier example-cluster --skip-final-snapshot` |
| example-target-sg | `arn:aws:ec2:us-east-1:111122223333:security-group/sg-0123456789abcdef0` | `aws ec2 delete-security-group --group-id sg-0123456789abcdef0` |
| example-dms-instance | `arn:aws:dms:us-east-1:111122223333:rep:EXAMPLEINSTANCE` | `aws dms delete-replication-instance --replication-instance-arn arn:aws:dms:us-east-1:111122223333:rep:EXAMPLEINSTANCE` |
| example-source-endpoint | `arn:aws:dms:us-east-1:111122223333:endpoint:EXAMPLESOURCE` | `aws dms delete-endpoint --endpoint-arn arn:aws:dms:us-east-1:111122223333:endpoint:EXAMPLESOURCE` |

## Connectivity checks

Table: Connectivity checks

| Check | Kind | Evidence |
| --- | --- | --- |
| Source reachable over IPv6 | IPv6 | verified · Source: `psql SELECT 1 from the check host` · Recorded 2026-05-12T10:50:00Z |
| Target reachable from the check host | Control | verified · Source: `psql SELECT 1 on the target` · Recorded 2026-05-12T10:58:00Z |
| DMS source endpoint test | DMS connection | verified · Source: `aws dms describe-connections` · Recorded 2026-05-12T10:59:00Z |
| DMS target endpoint test | DMS connection | verified · Source: `aws dms describe-connections` · Recorded 2026-05-12T10:59:30Z |

## Schema migration

Table: Schema applied

| Method | Evidence |
| --- | --- |
| pg_dump schema-only restore | verified · Source: `psql -f schema.sql` · Recorded 2026-05-12T10:58:00Z |

Table: Object parity

| Object | Source | Target | Match |
| --- | --- | --- | --- |
| Tables | 7 | 7 | match |
| Columns | 41 | 41 | match |
| Indexes | 12 | 12 | match |
| Primary keys | 7 | 7 | match |
| Unique | 3 | 3 | match |
| Check | 2 | 2 | match |
| Foreign keys | 6 | 6 | match |

Table: Skipped items

| Item | Reason |
| --- | --- |
| supabase_vault extension | Not available on Aurora |

## Pilot

Table: Pilot

| Scope | Tables | Duration (seconds) | Evidence |
| --- | --- | --- | --- |
| One table, full load and change capture | app_table_6 | 95 | verified · Source: `DMS task statistics` · Recorded 2026-05-12T11:00:00Z |

## Incidents and recovery

Table: Incidents

| At | What happened | Recovery | Evidence |
| --- | --- | --- | --- |
| 2026-05-12T10:45:00Z | The first connection attempt timed out | Opened the security group rule for the check host | verified |

## Open items

- Confirm the maintenance window with the application owner

_Generated by Supabase to AWS Migration Advisor - evidence recorded during the run; verify before sign-off._
