# Performance — baseline, comparison & Redshift sizing

> AI-facing knowledge: how to extract a representative Teradata workload, compare it
> against Redshift after migration, and size the target cluster from the source profile.
> The AI generates the extraction/replay runner; this doc is the knowledge.

## Purpose

1. Establish a Teradata **performance baseline** (workload + resource profile) →
   `output/performance/result/perf_baseline.json`.
2. **Compare** the same queries on Redshift after migration →
   `output/performance/result/perf_compare.json`.
3. Feed **Redshift sizing** from the source `inventory.json` (see Sizing below).

Inputs come from `references/teradata/discovery-queries.md` (`inventory.json`) plus the two
workload sources here. Both are **read-only**.

> **Source of truth:** the DBQL/ResUsage extraction queries in this doc ARE the source of
> truth. The skill ships no executable collector — the AI generates the runner at run time
> (BTEQ driver template in `references/teradata/discovery-queries.md` → Execution modes).

## Workload extraction (DBQL)

`DBC.DBQLogTbl` holds query history. It is **often disabled** — probe first
(`SELECT COUNT(*) FROM DBC.DBQLogTbl`); 0 rows → mark `query_log` unavailable and skip the
rich stats (the baseline still produces from AMPUsage + ResUsage).

```sql
-- Overall stats (one row; empty when logging off).
SELECT TRIM(CAST(COUNT(*) AS BIGINT)) || '|' ||
       TRIM(CAST(COUNT(DISTINCT UserName) AS INTEGER)) || '|' ||
       TRIM(CAST(CAST(AVG(AMPCPUTime) AS DECIMAL(18,4)) AS VARCHAR(40))) || '|' ||
       TRIM(CAST(CAST(MAX(AMPCPUTime) AS DECIMAL(18,4)) AS VARCHAR(40))) || '|' ||
       TRIM(CAST(SUM(TotalIOCount) AS BIGINT)) AS rec
FROM DBC.DBQLogTbl
HAVING COUNT(*) > 0;

-- Mix by StatementType (ETL vs BI → WLM queues).
SELECT TRIM(StatementType) || '|' || TRIM(CAST(COUNT(*) AS BIGINT)) AS rec
FROM DBC.DBQLogTbl GROUP BY StatementType ORDER BY COUNT(*) DESC;

-- Top query-issuing users.
SELECT TRIM(UserName) || '|' || TRIM(CAST(COUNT(*) AS BIGINT)) || '|' ||
       TRIM(CAST(CAST(SUM(AMPCPUTime) AS DECIMAL(18,4)) AS VARCHAR(40))) AS rec
FROM DBC.DBQLogTbl GROUP BY UserName ORDER BY COUNT(*) DESC;

-- Concurrency/peak proxy: query count by hour-of-day.
SELECT TRIM(CAST(EXTRACT(HOUR FROM StartTime) AS INTEGER)) || '|' ||
       TRIM(CAST(COUNT(*) AS BIGINT)) AS rec
FROM DBC.DBQLogTbl
GROUP BY EXTRACT(HOUR FROM StartTime)
ORDER BY EXTRACT(HOUR FROM StartTime);
```

`peak_hour` = the hour bucket with the max count; it sizes Concurrency Scaling / WLM slots.

## Resource extraction (ResUsage)

`DBC.ResUsageSpma` is the per-node system resource time series — node-level CPU/memory.
It is enabled at **node level** (`ctl`/`dbscontrol`), **not via SQL**.

> The shared test cluster now has `ResUsageSpma` logging **ON at a 60s interval**, so this
> query was validated against real samples (see the validated note below).

```sql
-- System resource summary (one row; empty when logging off).
--   cpu_busy% = (CPUUExec + CPUUServ) / (CPUUExec + CPUUServ + CPUIdle) * 100   [VALIDATED]
-- NOTE: ResUsageSpma.MemSize is NOT physical node RAM (see validated note below) — do not
-- derive total RAM from it. Source RAM for sizing comes from node spec / operator.
SELECT TRIM(CAST(COUNT(*) AS BIGINT)) || '|' ||
       TRIM(CAST(COUNT(DISTINCT NodeID) AS INTEGER)) || '|' ||
       TRIM(CAST(CAST(AVG((CPUUExec + CPUUServ) * 100.0
            / NULLIFZERO(CPUUExec + CPUUServ + CPUIdle)) AS DECIMAL(6,2)) AS VARCHAR(20))) || '|' ||
       TRIM(CAST(CAST(MAX((CPUUExec + CPUUServ) * 100.0
            / NULLIFZERO(CPUUExec + CPUUServ + CPUIdle)) AS DECIMAL(6,2)) AS VARCHAR(20))) AS rec
FROM DBC.ResUsageSpma
HAVING COUNT(*) > 0;
```

**Gotcha:** `EXTRACT(HOUR FROM ResUsageSpma.TheTimestamp)` fails (Failure 5326) — a
per-hour ResUsage breakdown needs a different time column/derivation than the DBQL
`StartTime` form above. Keep ResUsage to the summary until the time grain is validated.

> **Validated live (12,272 samples / 2 nodes):** the cpu-busy formula is
> correct; the dev cluster is near-idle (avg **0.05%**, max **2.13%**). `MemSize` is **not**
> physical RAM (~126,844 per sample — not bytes), so the RAM-from-MemSize derivation was
> dropped. Source RAM for memory-bound sizing must come from node spec / operator — see
> `references/teradata/sizing.md`.

## Baseline → compare

### Selecting the baseline queries

Rank from DBQL, but **filter first** — an unfiltered top-N ranks failures and no-ops as if they
were workload.

```sql
-- Top-N real, replayable, DISTINCT statements. Three things are load-bearing here and each has a
-- note below: the filters, the TOP n, and the fact that dedup happens INSIDE the cut, not after it.
-- Elapsed: take the difference as INTERVAL DAY(4) TO SECOND(6) and convert to seconds. The
-- qualifier is not cosmetic — see the elapsed bullet: the bare SECOND(4) form aborts the whole
-- query (error 7453) once any statement exceeds 9999 s, and SECOND(4) inside DAY TO SECOND means
-- *fractional* precision, which overflows on DBQL's 6-digit timestamps.
WITH filtered AS (
  SELECT l.ProcID, l.QueryID,   -- ProcID travels with QueryID: it is half the DBQLSqlTbl join key
                                -- and the first PI column of both DBQL tables (verified, DBC.IndicesV)
         (l.FirstRespTime - l.StartTime) DAY(4) TO SECOND(6) AS elapsed_iv,
         l.AMPCPUTime, l.TotalIOCount, l.NumResultRows,
         -- normalization key: collapse the whitespace DBQL preserves between executions.
         -- One REGEXP_REPLACE, not nested OREPLACE — see the dedup bullet for why.
         TRIM(REGEXP_REPLACE(l.QueryText, '\s+', ' ', 1, 0)) AS norm_text
  FROM DBC.DBQLogTbl l
  WHERE l.QueryText LIKE '%<source_db>%'   -- scope by qualified name: logged queries often run
                                           -- under a different DefaultDatabase
    AND l.ErrorCode = 0                    -- exclude FAILED statements
    AND l.StatementType = 'Select'         -- exclude macro EXEC / DDL / DML
    AND l.NumResultRows > 0                -- exclude no-op scans
    AND l.FirstRespTime IS NOT NULL
),
ranked AS (
  -- one row per distinct statement, keeping its slowest observed execution. Window functions, not
  -- GROUP BY + MAX/MIN: the row kept has to be a real execution (see the dedup bullet).
  SELECT f.*,
         -- seconds as a number: sorts numerically and drops straight into td_runtime_s below
         EXTRACT(DAY    FROM elapsed_iv) * 86400
       + EXTRACT(HOUR   FROM elapsed_iv) * 3600
       + EXTRACT(MINUTE FROM elapsed_iv) * 60
       + EXTRACT(SECOND FROM elapsed_iv)                                     AS elapsed_s,
         COUNT(*)     OVER (PARTITION BY norm_text)                          AS exec_count,
         ROW_NUMBER() OVER (PARTITION BY norm_text ORDER BY elapsed_iv DESC) AS rn
  FROM filtered f
)
SELECT TOP 20 ProcID, QueryID, elapsed_s, AMPCPUTime, TotalIOCount, NumResultRows, exec_count
FROM ranked
WHERE rn = 1
ORDER BY elapsed_s DESC;
```

- **The interval qualifier on `elapsed` is a hard abort, not a formatting choice.** In a bare
  `(FirstRespTime - StartTime) SECOND(4)` the `4` is the **leading field** precision, so the value
  caps at 9999 seconds; the first statement that ran longer fails with **error 7453, interval field
  overflow**, and takes the entire ranking query with it. Verified on 20.00.30.77: 9,999 s returns,
  10,000 s (2h46m40s) errors. A query whose job is to find the slowest statements must not break on
  the slowest statements. Inside `DAY TO SECOND` the same number means something else — `SECOND(n)`
  there is the **fractional** precision — so `DAY(4) TO SECOND(4)` overflows on DBQL's 6-digit
  timestamps: verified, it fails 7453 against real `DBQLogTbl` rows where nothing ran longer than a
  second. `DAY(4) TO SECOND(6)` is the form that holds both ends, and intervals order correctly
  across the old boundary (verified: 1 day > 9,999 s > 0.5 s under `ORDER BY ... DESC`). Report
  **numeric seconds** rather than the interval: `perf_baseline.json.td_runtime_s` is a number, while
  the interval renders as `1 05:00:00.000000`. The four `EXTRACT` terms convert it — verified, a
  29-hour interval yields exactly `104400.000000`.
- **`ErrorCode = 0` is not optional.** A failed statement's elapsed time is the cost of a parse
  error, not a workload. Observed: a broken source macro (error 3504, 0 CPU, 0 IO, 0 rows) ranked
  #3 and produced a confident "+298% regression" against target procedures that had actually run.
- **The `LIKE` scope runs against a truncated column — know the limit before you trust the ranking.**
  `DBQLogTbl.QueryText` is `VARCHAR(20000)` on 20.00.30.77 (verified; the cap is a DBQL configuration
  option and can be lower). A statement long enough to push its only qualified reference to
  `<source_db>` past the cap is **silently missing from the top-N** — and long statements are exactly
  what this ranking exists to find, so the filter fails hardest on the queries that matter most.
  Three options, in order of reliability:
  1. Scope on the reassembled full text: join `DBC.DBQLSqlTbl` on `QueryID` + `ProcID`, concatenate
     in `SqlRowNo` order, and apply the `LIKE` to that. Correct regardless of length, and you need
     the join anyway for replay (next bullet).
  2. Add `OR l.DefaultDatabase = '<source_db>'` to catch statements that ran *in* the database
     without qualifying names. Widens coverage but does not replace option 1 — `DefaultDatabase` is
     the **session** default, so cross-database queries are attributed to whichever database the
     session happened to be in.
  3. Keep the plain `LIKE` and state the limitation in the report, so a reader knows the top-N is
     "longest statements under 20,000 characters" rather than "longest statements".

  **If you widen the scope, parenthesise it.** `AND` binds tighter than `OR`, so appending a bare
  `OR l.DefaultDatabase = '<source_db>'` to the existing `AND` chain lets the `LIKE` branch escape
  every exclusion filter — failed statements and no-op scans flow straight back into the top-N,
  which is the opposite of what the bullet above insists on:

  ```sql
  WHERE (l.QueryText LIKE '%<source_db>%' OR l.DefaultDatabase = '<source_db>')  -- scope: one group
    AND l.ErrorCode = 0
    AND l.StatementType = 'Select'
    AND l.NumResultRows > 0
    AND l.FirstRespTime IS NOT NULL
  ```

- **De-duplicate INSIDE the `TOP n` cut, not after it.** DBQL logs every execution, so one hot query
  run three times takes three slots — and if the cut happens first, a handful of frequently-run
  statements consume most of the 20 and leave a thin replay set. That is why the query above ranks
  in a CTE and applies `TOP 20` to the `rn = 1` rows. Three details are easy to get wrong:
  - **`DISTINCT QueryText` is insufficient** — duplicates differ in indentation and line breaks, so
    they need a normalization key. Use one `REGEXP_REPLACE(..., '\s+', ' ', 1, 0)`, not a chain of
    `OREPLACE(..., '  ', ' ')`: `OREPLACE` substitutes non-overlapping pairs in a single pass, so a
    run of *n* spaces only halves. Verified on 20.00.30.77 — `a` + 5 spaces + `b` collapses to 3
    spaces after one pass and 2 after two passes, while the regex form gives a single space. Same
    result with `CR`/`LF` in the mix: the `OREPLACE` chain leaves three spaces, the regex leaves one.
    Under the `OREPLACE` key two executions that differ only in indentation get **different** keys
    and never dedup, which is precisely the failure the key exists to prevent.
  - **Keep a real row, not a synthetic one.** `GROUP BY norm_text` with `MAX(elapsed)` and
    `MIN(QueryID)` picks each value independently, so the reported `(ProcID, QueryID)` can belong to
    a different execution than the reported elapsed time — a pair that never occurred, replayed as
    if it had. `ROW_NUMBER() OVER (PARTITION BY norm_text ORDER BY elapsed_iv DESC)` keeps one actual
    execution with all of its own measurements.
  - **Carry `ProcID`.** The full-text join below is on `ProcID` + `QueryID`, and `ProcID` is the
    first PI column of both `DBQLogTbl` and `DBQLSqlTbl` (verified via `DBC.IndicesV`), so keeping
    it makes the join a PI join instead of a redistribution.

  Verified on 20.00.30.77: the query runs as written and returns 20 rows, the top row's
  `(ProcID, QueryID)` resolves to exactly one real `DBQLogTbl` row, and 4 of the 20 rows represented
  more than one execution — slots the un-deduped form would have wasted. (That share is
  workload-dependent; what is stable is that dedup happens before the cut.) `exec_count` is kept
  because a statement that ran 400 times may matter more than a slower one that ran once.
- **`DBQLogTbl.QueryText` truncates long SQL.** Take the full text from `DBC.DBQLSqlTbl`, joined
  on `QueryID` + `ProcID`, ordered by `SqlRowNo` — otherwise you replay a fragment and compare
  the wrong query.

### Replay

- Run the *converted* queries (per `references/teradata/conversion-rules.md`) on Redshift; capture
  runtime from `SYS_QUERY_HISTORY` (`elapsed_time`, `execution_time`, `queue_time`, in
  microseconds) and confirm `result_cache_hit` is false for each warm run. Before citing an
  `STL_`/`SVL_`/`STV_` view instead (`STL_QUERY`, `SVL_QUERY_REPORT`, …), look it up in AWS's
  [system-view migration map](https://docs.aws.amazon.com/redshift/latest/dg/sys_view_migration.html):
  a provisioned-only view fails on a Serverless workgroup, and the map names its SYS replacement.
- **Translate, exclude, never estimate.** A top-N can contain constructs with no Redshift
  equivalent — a macro becomes stored procedures with a `CALL` + `FETCH` call shape, so a macro
  `EXEC` is not a like-for-like row in a timing table. Convert what converts, exclude what does
  not *with the reason stated*, and never fill a cell with an estimate.
- Quote identifiers that Redshift rejects but Teradata accepts. `delta` is one of them. The
  measured lists are under *Identifiers that collide with Redshift keywords* in
  `conversion-rules.md`.

### Compare

- Per-query and aggregate deltas; flag regressions.
- **Verify row-count parity per pair before reporting a timing.** Different row counts mean the
  two sides ran different queries.

**Fairness notes:** use the query log to *identify* the workload, then **measure both platforms
under one protocol** — historical source timings against freshly-measured target timings is not a
like-for-like result. On Redshift, `SET enable_result_cache_for_session TO off` so warm numbers
reflect execution, not a cache hit; run each statement N ≥ 3 times per side, reporting run 1 as
cold and the median of runs 2..N as warm. Match concurrency (the dev cluster has a **system
concurrency limit of 2**) and document WLM/queue settings on both sides. Report dataset size and
source-cluster load alongside the result: a near-idle box at demo scale demonstrates conversion
correctness and query shape, not a production performance verdict.

### `perf_baseline.json` (Teradata)

```json
{
  "source": "teradata",
  "window": { "from": null, "to": null, "note": "DBQL retention window" },
  "query_stats": {
    "total_queries": 0, "distinct_users": 0,
    "avg_amp_cpu": 0.0, "max_amp_cpu": 0.0, "total_io": 0,
    "by_statement": [{ "statement_type": "Select", "count": 0 }],
    "by_hour": [{ "hour": 0, "count": 0 }],
    "top_users": [{ "user": "tester", "count": 0, "cpu": 0.0 }],
    "peak_hour": null, "peak_hour_count": 0
  },
  "resource_stats": {
    "sample_count": 0, "node_count": 2,
    "avg_cpu_busy_pct": null, "max_cpu_busy_pct": null
  },
  "representative_queries": [
    { "id": "q1", "sql": "...", "td_runtime_s": 0.0, "amp_cpu": 0.0, "io": 0 }
  ]
}
```

### `perf_compare.json` (Redshift vs Teradata)

```json
{
  "pairs": [
    { "id": "q1", "td_runtime_s": 0.0, "rs_runtime_s": 0.0, "delta_pct": 0.0, "status": "ok|regression" }
  ],
  "aggregate": { "queries": 0, "median_delta_pct": 0.0, "regressions": 0 },
  "notes": "warm-cache, concurrency-matched"
}
```

`query_stats` / `resource_stats` reuse the `inventory.json` workload shape
(`references/teradata/discovery-queries.md`) — populated only when DBQL / ResUsage are available.

## Redshift sizing

Sizing the Redshift target from this profile (provisioned or Serverless first, then RG node
type + count or Serverless RPUs, CPU- vs memory-bound decision, concurrency/WLM) is covered in
**`references/teradata/sizing.md`**. Performance feeds it
the workload signals: `resource_stats.avg_cpu_busy_pct` (bottleneck) and `query_stats`
(peak-hour concurrency + statement mix for WLM).

> Source endpoints come from `migration-config.yaml` — operator-provided, never hard-coded
> in the skill.
