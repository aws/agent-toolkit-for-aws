# Query Rewrites — DSQL-Specific

SQL rewrites that address Aurora DSQL-specific behaviors and optimizer constraints. These SHOULD be recommended when the plan reveals inefficiency unique to DSQL's distributed architecture. Read only the section that matches the observed pattern.

## Available Rewrites

| Pattern Detected                                          | Section                                                                                                 |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| COUNT(*) timeout on large table                           | [Replace COUNT(*) with reltuples Estimate](#replace-count-with-reltuples-estimate)                      |
| Join count exceeds DP threshold                           | [Split Large Joins for DP Join Ordering](#split-large-joins-for-dp-join-ordering)                       |
| Storage Lookup with high rows or loops + LIMIT discarding | [CTE Late Materialization to Defer Storage Lookups](#cte-late-materialization-to-defer-storage-lookups) |

---

## Replace COUNT(*) with reltuples Estimate

When a query performs `COUNT(*)` on a large table, rewrite to use the `reltuples` value from `pg_class` for an approximate row count. This is a common workaround for cases where `COUNT(*)` is too slow or times out on large tables.

**SHOULD apply when:** An approximate count is acceptable and the table is large enough that `COUNT(*)` is prohibitively expensive.

**Staleness warning:** `reltuples` reflects the last `ANALYZE` run. MUST warn the user that the value MAY be stale on write-heavy or recently created tables (DSQL does not populate `pg_stat_user_tables.last_analyze`). A value of `-1` means statistics have never been gathered — treat as "unknown" and recommend running `ANALYZE` first.

**SHOULD skip when:** The application requires an exact count.

```sql
-- Original
SELECT COUNT(*) AS exact_count
FROM big_table;

-- Rewritten (DSQL) — NULL means never analyzed (-1); run ANALYZE first
SELECT NULLIF(reltuples, -1)::bigint AS estimated_count
FROM pg_class
WHERE oid = 'public.big_table'::regclass;
```

```sql
-- Not applicable: exact count required
SELECT COUNT(*) AS exact_count
FROM big_table;
```

---

## Split Large Joins for DP Join Ordering

When a query joins more tables than the optimizer's DP threshold, rewrite it into multiple subqueries each joining no more tables than the threshold, then join the subquery results. The agent MUST run `SHOW join_collapse_limit;` on the target cluster to determine the actual threshold rather than assuming a fixed value (default is **8** on Aurora DSQL).

This allows the PostgreSQL-based DSQL engine to apply dynamic-programming (DP) join ordering within each smaller block, producing a better overall join plan than a greedy algorithm on many tables.

**SHOULD apply when:** The total number of joined tables exceeds the DP threshold (`join_collapse_limit` or `from_collapse_limit`). Partition the join into CTEs each with table count at or below the threshold, push down relevant filters, and join the CTE results.

**SHOULD skip when:** The total table count is at or below the threshold, or splitting would prevent necessary cross-block optimizations.

```sql
-- Original (11 tables — exceeds default DP threshold of 8)
SELECT *
FROM R1
  JOIN R2 ON R1.id = R2.r1_id
  JOIN R3 ON R2.id = R3.r2_id
  JOIN R4 ON R3.id = R4.r3_id
  JOIN R5 ON R4.id = R5.r4_id
  JOIN R6 ON R5.id = R6.r5_id
  JOIN R7 ON R6.id = R7.r6_id
  JOIN R8 ON R7.id = R8.r7_id
  JOIN R9 ON R8.id = R9.r8_id
  JOIN R10 ON R9.id = R10.r9_id
  JOIN R11 ON R10.id = R11.r10_id
WHERE Filters;

-- Rewritten (DSQL) — split into two CTEs, each ≤ 8 tables
WITH
  sub1 AS (
    SELECT R1.id, R6.id AS r6_id, R6.col
    FROM R1
      JOIN R2 ON R1.id = R2.r1_id
      JOIN R3 ON R2.id = R3.r2_id
      JOIN R4 ON R3.id = R4.r3_id
      JOIN R5 ON R4.id = R5.r4_id
      JOIN R6 ON R5.id = R6.r5_id
    WHERE <Filter 1>
  ),
  sub2 AS (
    SELECT R7.r6_id, R11.col
    FROM R7
      JOIN R8 ON R7.id = R8.r7_id
      JOIN R9 ON R8.id = R9.r8_id
      JOIN R10 ON R9.id = R10.r9_id
      JOIN R11 ON R10.id = R11.r10_id
    WHERE <Filter 2>
  )
SELECT *
FROM sub1
JOIN sub2 ON sub1.r6_id = sub2.r6_id;
```

```sql
-- Not applicable: total tables ≤ DP threshold
SELECT *
FROM R1
  JOIN R2 ON R1.id = R2.id
  JOIN R3 ON R2.id = R3.id
  JOIN R4 ON R3.id = R4.id
WHERE Filters;
```

---

## CTE Late Materialization to Defer Storage Lookups

When a query combines filtering, ordering, and LIMIT with columns not fully covered by an index, DSQL performs a Storage Lookup for every matching row — including rows discarded by LIMIT. Use a CTE to narrow first using only indexed columns, then join back for remaining columns on only the final rows.

**SHOULD apply when:** The query has a LIMIT that returns far fewer rows than the filter matches, the EXPLAIN plan shows a Storage Lookup with a high row or loop count relative to the final row count, and an index covers every column the CTE reads — the filter, the ORDER BY and the join-back key. The join-back key MUST be the primary key (or another unique key), or the join returns more rows than the LIMIT. A DSQL secondary index does not supply the primary key to an Index Only Scan unless the key is listed in `INCLUDE`; without it the CTE still performs a Storage Lookup per matching row.

**SHOULD skip when:** The filter is already highly selective (matching close to the LIMIT count), or all projected columns are in the index.

```sql
-- Before: Storage Lookup on every matching row, LIMIT discards most
SELECT customer_id, balance, status, created_at
FROM account
WHERE status = 'active'
ORDER BY created_at DESC
LIMIT 10;

-- After: CTE narrows to 10 rows using indexed columns, then fetches remaining
-- (account_id is the primary key; the index includes it so the CTE is an Index Only Scan)
CREATE INDEX ASYNC account_status_created_idx ON account (status, created_at) INCLUDE (account_id);

WITH candidates AS (
    SELECT account_id, created_at
    FROM account
    WHERE status = 'active'
    ORDER BY created_at DESC
    LIMIT 10
)
SELECT a.customer_id, a.balance, a.status, a.created_at
FROM candidates c
JOIN account a ON a.account_id = c.account_id
ORDER BY a.created_at DESC;
```

```sql
-- Not applicable: filter already selective (returns ~10 rows)
SELECT customer_id, balance
FROM account
WHERE customer_id = '4b18a761-5870-4d7c-95ce-0a48eca3fceb'::uuid
LIMIT 10;
```
