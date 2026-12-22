# Supabase to Aurora PostgreSQL Migrate Report

## Summary

Verdict: **Rolled back**

The rehearsal switch failed on writes; the application is back on the source

Table: Report details

| Field | Value |
| --- | --- |
| Project | example-project |
| Run ID | 0512-1030 |
| Phase | Migrate |
| Generated at | 2026-05-12T14:00:00Z |
| Recorded times | When each result was written to the results file |
| Verdict | Rolled back |
| Open items | 1 |
| Tables matching | 7 of 7 |

Table: Evidence by status

| Status | Rows |
| --- | --- |
| verified | 17 |
| not verified live | 0 |
| not checked | 5 |
| failed | 0 |

Next step: Review the incidents and the rollback evidence before another attempt.

## Path and timeline

Table: Path and recorded times

| Setting | Value |
| --- | --- |
| Path | Online (DMS) |
| Reason | Online DMS selected to keep the write stop short |
| Started at | 2026-05-12T12:00:00Z |
| Load finished at | 2026-05-12T12:20:00Z |
| Change lag at cutover (seconds) | 1 |
| Cutover at | Not recorded |

Table: Timing of the run

| Event | At | Duration (seconds) | Note |
| --- | --- | --- | --- |
| Full load | 2026-05-12T12:20:00Z | 1200 | 7 tables |
| Validation | 2026-05-12T12:45:00Z | 300 | DMS validation |

## Data validation

Counts method: count(\*) and md5 of the ordered primary key list per table, session time zone UTC, same query on source and target

Tables in the source inventory: 7.

Table: Row counts and md5 per table

| Table | Source rows | Target rows | Source md5 | Target md5 | Match | DMS validation | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| app_table_1 | 3 | 3 | `11111111111111111111111111111111` | `11111111111111111111111111111111` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_2 | 7 | 7 | `22222222222222222222222222222222` | `22222222222222222222222222222222` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_3 | 10 | 10 | `33333333333333333333333333333333` | `33333333333333333333333333333333` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_4 | 9 | 9 | `44444444444444444444444444444444` | `44444444444444444444444444444444` | match | Mismatched records | verified · Source: `count and md5 query on both databases, plus the control query` · Recorded 2026-05-12T13:05:00Z |
| app_table_5 | 10 | 10 | `55555555555555555555555555555555` | `55555555555555555555555555555555` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_6 | 4 | 4 | `66666666666666666666666666666666` | `66666666666666666666666666666666` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |
| app_table_7 | 0 | 0 | `77777777777777777777777777777777` | `77777777777777777777777777777777` | match | Validated | verified · Source: `count and md5 query on both databases` · Recorded 2026-05-12T13:00:00Z |

## DMS validation

Table: DMS validation state per table

| Table | DMS validation | Decoded conclusion |
| --- | --- | --- |
| app_table_1 | Validated | No decoding needed |
| app_table_2 | Validated | No decoding needed |
| app_table_3 | Validated | No decoding needed |
| app_table_4 | Mismatched records | Representation difference |
| app_table_5 | Validated | No decoding needed |
| app_table_6 | Validated | No decoding needed |
| app_table_7 | Validated | No decoding needed |

Table: Decoded validation differences

| Table | Control query | Source lookup | Target lookup | Conclusion | Failed rows | Columns | Note |
| --- | --- | --- | --- | --- | --- | --- | --- |
| app_table_4 | `SELECT count(*) FROM app_table_4 WHERE flag IS TRUE` | 5 rows where flag is true | 5 rows where flag is true | Representation difference | Not recorded | Not recorded | A boolean column is stored as t/f on the source and true/false on the target. The values are equal. |

## Change data capture test

Table: Change data capture test

| Step | Evidence |
| --- | --- |
| Round trip | verified · Source: `insert, update and delete on the source, then a count on the target` · Recorded 2026-05-12T13:30:00Z |
| Insert | verified · Source: `new row visible on the target` · Recorded 2026-05-12T13:30:00Z |
| Update | verified · Source: `changed value visible on the target` · Recorded 2026-05-12T13:31:00Z |
| Delete | verified · Source: `row gone from the target` · Recorded 2026-05-12T13:32:00Z |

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
| Application refactor | verified · Source: `build and unit tests on the branch` · Recorded 2026-05-12T13:10:00Z |
| Constraint error test | verified · Source: `duplicate key insert rejected` · Recorded 2026-05-12T13:20:00Z |

## Cutover

Cutover steps verified: 2 of 4.

Table: Cutover steps

| No. | Step | State | Evidence |
| --- | --- | --- | --- |
| 1 | Rehearsal: switch the application to the target | Done | verified · Source: `preview deployment against the target` · Recorded 2026-05-12T13:40:00Z |
| 2 | Rehearsal: point the application back to the source | Done | verified · Source: `preview deployment against the source` · Recorded 2026-05-12T13:45:00Z |
| 3 | Stop writes on the source | Pending | not checked · Reason: Cutover waits for another attempt |
| 4 | Switch the application to the target | Pending | not checked · Reason: Cutover waits for another attempt |

## Rollback

Table: Rollback plan

| Setting | Value |
| --- | --- |
| Plan | Point the application back to the source, which stays writable until the stabilization window ends |
| Rehearsed | yes |

Table: Rollback rehearsal

| Check | Evidence |
| --- | --- |
| Rehearsal | verified · Source: `rehearsal switch to the target and back` · Recorded 2026-05-12T13:45:00Z |

Table: Stabilization window

| Setting | Value |
| --- | --- |
| Status | Not started |
| Period (days) | 7 |
| Ends on | Not recorded |

## Source cleanup

Table: Source cleanup checklist

| Item | Name | State | Evidence |
| --- | --- | --- | --- |
| logical replication slot | example_slot | Pending | not checked · Reason: Cleanup waits for the end of the stabilization window |
| awsdms tables | awsdms\_\* | Pending | not checked · Reason: Cleanup waits for the end of the stabilization window |
| publication | example_publication | Pending | not checked · Reason: Cleanup waits for the end of the stabilization window |

## Incidents and recovery

Table: Incidents

| At | What happened | Recovery | Evidence |
| --- | --- | --- | --- |
| 2026-05-12T13:42:00Z | The rehearsal switch showed write errors on one table | Pointed the application back to the source and stopped the rehearsal | verified |

## Open items

- Find the cause of the write errors before another cutover attempt

_Generated by Supabase to AWS Migration Advisor - evidence recorded during the run; verify before sign-off._
