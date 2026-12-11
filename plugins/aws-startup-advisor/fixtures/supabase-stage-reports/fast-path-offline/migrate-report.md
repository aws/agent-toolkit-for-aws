# Supabase to Aurora PostgreSQL Migrate Report

## Summary

Verdict: **Cutover complete**

Data verified and cutover steps verified; stabilization continues

Table: Report details

| Field | Value |
| --- | --- |
| Project | example-project |
| Run ID | 0512-1030 |
| Phase | Migrate |
| Generated at | 2026-05-12T14:00:00Z |
| Recorded times | When each result was written to the results file |
| Verdict | Cutover complete |
| Open items | 1 |
| Tables matching | 7 of 7 |

Table: Evidence by status

| Status | Rows |
| --- | --- |
| verified | 13 |
| not verified live | 2 |
| not checked | 4 |
| failed | 0 |

Next step: Modernize is next.

## Path and timeline

Table: Path and recorded times

| Setting | Value |
| --- | --- |
| Path | Offline |
| Reason | Small database, short write stop accepted |
| Target database | app_db |
| Rehearsal | Online (DMS) on app_db_test: A full-load-and-cdc task ran on a test database; the application data moved through the one-time copy |
| Started at | 2026-05-12T12:00:00Z |
| Load finished at | 2026-05-12T12:20:00Z |
| Change lag at cutover (seconds) | Not recorded |
| Cutover at | 2026-05-12T13:50:00Z |

Table: Timing of the run

| Event | At | Duration (seconds) | Note |
| --- | --- | --- | --- |
| Full load | 2026-05-12T12:20:00Z | 1200 | 7 tables |

## Data validation

Counts method: count(\*) and md5 of the ordered primary key list per table, session time zone UTC, same query on source and target

Tables in the source inventory: 7.

Table: Row counts and md5 per table

| Table | Source rows | Target rows | Source md5 | Target md5 | Match | DMS validation | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| app_table_1 | 3 | 3 | `11111111111111111111111111111111` | `11111111111111111111111111111111` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_2 | 7 | 7 | `22222222222222222222222222222222` | `22222222222222222222222222222222` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_3 | 10 | 10 | `33333333333333333333333333333333` | `33333333333333333333333333333333` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_4 | 9 | 9 | `44444444444444444444444444444444` | `44444444444444444444444444444444` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_5 | 10 | 10 | `55555555555555555555555555555555` | `55555555555555555555555555555555` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_6 | 4 | 4 | `66666666666666666666666666666666` | `66666666666666666666666666666666` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_7 | 0 | 0 | `77777777777777777777777777777777` | `77777777777777777777777777777777` | match | not applicable | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |

## DMS validation

Table: DMS validation

| Item | Result |
| --- | --- |
| DMS validation | Not applicable: the migration path is offline |

## Change data capture test

Table: Change data capture test

| Step | Evidence |
| --- | --- |
| Round trip | not checked · Reason: Offline path: no change capture runs |

## Application switch

Table: Application and preview

| Setting | Value |
| --- | --- |
| Branch | feat/aurora-data-layer |
| Preview deployment name | example-preview |
| Pages read | /items |
| Write actions | create item |
| Database role used | app_readwrite |

Table: Application checks

| Check | Evidence |
| --- | --- |
| Application refactor | not verified live · Reason: Preview deployment not run in this session |
| Preview deployment | not verified live · Reason: Preview deployment not run in this session |
| Constraint error test | not checked · Reason: No constraint violation was attempted |

## Cutover

Production cutover steps verified: 4 of 4. Rehearsal steps verified: 2 of 2.

Table: Cutover steps

| No. | Step | Scope | State | Evidence |
| --- | --- | --- | --- | --- |
| 1 | Stop writes on the source | Production | Done | verified · Source: `application set to read-only, write attempt rejected` · Recorded 2026-05-12T13:50:00Z |
| 2 | Final sync check | Production | Done | verified · Source: `change lag read from the DMS task` · Recorded 2026-05-12T13:50:00Z |
| 3 | Reset sequences | Production | Done | verified · Source: `sequence values compared with max(id)` · Recorded 2026-05-12T13:50:00Z |
| 4 | Switch the application to the target | Production | Done | verified · Source: `production smoke test against the target` · Recorded 2026-05-12T13:50:00Z |
| 5 | Rehearsal: stop the DMS task | Rehearsal | Done | verified · Source: `task state read after the stop` · Recorded 2026-05-12T14:00:00Z · Reached stopped in about one minute |
| 6 | Rehearsal: switch a local app to the test database | Rehearsal | Done | verified · Source: `local app switched by one environment variable` · Recorded 2026-05-12T14:00:00Z · Reads and writes passed; rolled back to the main database |

## Rollback

Table: Rollback plan

| Setting | Value |
| --- | --- |
| Plan | Point the application back to the source, which stays writable until the stabilization window ends |
| Rehearsed | no |

Table: Rollback rehearsal

| Check | Evidence |
| --- | --- |
| Rehearsal | not checked · Reason: No rehearsal run |

Table: Stabilization window

| Setting | Value |
| --- | --- |
| Status | In progress |
| Period (days) | 7 |
| Ends on | 2026-05-19 |

## Source cleanup

Table: Source cleanup checklist

| Item | Name | State | Evidence |
| --- | --- | --- | --- |
| temporary role | example_migration_role | Not applicable | not checked · Reason: Offline path: no role was created on the source |

## Incidents and recovery

No incidents were recorded.

## Open items

- Run the source cleanup after the stabilization window

_Generated by Supabase to AWS Migration Advisor - evidence recorded during the run; verify before sign-off._
