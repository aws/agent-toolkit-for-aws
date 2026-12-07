# Validation patterns

> AI-facing knowledge: comparison strategies the AI uses to **generate** validation scripts.
> Distilled from the proven pre-restructure `tools/validation/data_validator.py`.

## Purpose
Prove the migrated data matches the source, producing
`output/validation/result/validation_report.json` for reporting to consume. Input is the
table list + source counts from `migration_manifest.json` (see `data-migration-patterns.md`).

## The six checks
Run per table; each contributes to the table's pass/fail verdict.

| Check | What it compares | Source SQL | Target SQL |
|-------|------------------|-----------|-----------|
| **row_counts** | total rows | `SELECT COUNT(*) FROM t` | `SELECT COUNT(*) FROM t` |
| **aggregates** | numeric integrity | `SUM/MIN/MAX(col)`; `AVG(CAST(col AS DOUBLE PRECISION))`; `COUNT(DISTINCT key)` | same, with the same cast |
| **sample_data** | row-level fidelity | dialect-aware sample (below) | `... ORDER BY key LIMIT n` |
| **schema_comparison** | column parity | `DBC.ColumnsV` (by `ColumnId`) | `information_schema.columns` |
| **null_analysis** | NULL distribution | `COUNT(*) WHERE col IS NULL` | same |
| **referential_integrity** | join correctness per fact→dim edge | orphan count + join-grain aggregate (below) | same |

A run defaults to all six; callers can select a subset. The first five are per-table;
**referential_integrity is per-relationship** and is the only one that can catch a re-keyed load
(see below) — the other five all pass while every join is wrong.

## Tolerance & matching rules

- **Counts (row counts, COUNT DISTINCT, NULL counts):** **exact** match required. Any difference is a failure.
- **Numeric aggregates (SUM/MIN/MAX/AVG):** match within a **relative tolerance** to absorb
  float/decimal representation differences between engines:
  - `FLOAT_TOLERANCE = 0.0001` (0.01%).
  - Equal values match. If source is `0`, target must be `0`. Otherwise match when
    `abs(src - tgt) / abs(src) <= FLOAT_TOLERANCE`.
  - Use exact comparison for integer/decimal keys where any drift is meaningful; reserve the
    tolerance for floating aggregates.
- **Cast `AVG` to the same non-integer type on both engines.** On an integer column Redshift's
  `AVG` returns a truncated integer (`AVG` of 1, 2, 4 → `2`), while Teradata returns `FLOAT`
  (`2.333…`) (both verified). An uncast compare therefore fails correctly migrated data, and the
  tolerance cannot absorb it. Cast to `DOUBLE PRECISION` on both sides, or to `DECIMAL(38,6)`.
- **NULL handling:** a `NULL` aggregate is treated as `0` for comparison (`... or 0`) so an
  empty column doesn't crash the compare; NULL **counts** themselves are compared exactly.

## Sample comparison (dialect-aware)
Teradata and Redshift differ in row-limit syntax, so generate the source query per dialect and
always order by a stable key so both sides return the same rows:

```sql
-- Teradata source
SELECT TOP <n> * FROM <table> ORDER BY <key>;
-- Redshift source (non-teradata) and Redshift target
SELECT * FROM <table> ORDER BY <key> LIMIT <n>;
```

Compare the returned row sets for equality. Default sample size `100`. For stronger coverage,
sample on a hashed key set rather than just the top-N.

## Schema comparison

- **Source:** Teradata has no `information_schema` (on 20.00.30.77, `information_schema.columns`
  returns error 3802, database does not exist), so read its catalog:
  `SELECT TRIM(ColumnName), ColumnType, Nullable FROM DBC.ColumnsV WHERE DatabaseName = '<db>'
  AND TableName = '<table>' ORDER BY ColumnId` (verified). `ColumnType` is a padded two-letter code
  (`I`, `CF`, `DA`, …) and `Nullable` is `Y`/`N`, so trim both before comparing.
- **Target:** `information_schema.columns` (name, type, nullable) ordered by `ordinal_position`.
- Compare column **count** and **names** (case-insensitive); type parity is informational given
  the TD→RS type mapping.
- If the source query cannot run (for example, no `SELECT` on `DBC.ColumnsV`), report the check as
  `warning` with the error, not `pass`: a check that never compared anything must not show green.

## Status determination
Per table, collect the failing checks and the checks that reported `warning`. The table is `fail` if
**any** check fails, else `warning` if any check reported `warning`, else `pass`. A check that
**raises an exception** marks the table `fail` (never swallow the error silently).

```
failures = [
  row_count             if row_count present and not match,
  aggregates            if any aggregate not match,
  sample_data           if sample rows differ,
  schema                if schema mismatch,
  null                  if any null count differs,
  referential_integrity if any edge has match = false — do not restate the conditions here, read
                        them off the single derivation below, which includes the direction-aware
                        null_fks clause (an increase is key loss and fails; a decrease sets a review
                        flag and fails through the grain digest),
]
warnings = [each check that reported `warning`, with its error, e.g. "schema: no SELECT on DBC.ColumnsV"]
status = "fail" if failures else ("warning" if warnings else "pass")
```

**One derivation, referenced twice.** This list used to spell out its own version of the referential
condition, and every correction to the `match` derivation below left this copy stale — including the
direction-aware NULL-FK fix, which passed a key-dropping load here while failing it below. The list
now points at the derivation instead of paraphrasing it, so there is one place to get it wrong.

`warning` is reserved for non-blocking discrepancies (e.g. the schema comparison could not read the
source catalog). It does not fail the table, and it does not count as passed either: a check that
never compared anything must not show green. Record the `warnings` list on the table entry so the
report can say which check did not run.

## Referential integrity (surrogate-key check)

Counts and per-column aggregates **cannot** detect a broken join. If a load regenerated an
`IDENTITY` surrogate key (see `data-migration-patterns.md` §4 — `EXPLICIT_IDS`), every fact row
still loads, row counts match, and `SUM`/`MIN`/`MAX` on the measure columns all match — while
each foreign key points at the wrong dimension row. The only check that catches it compares a
join, so run one per fact→dimension edge:

```sql
-- 1. Orphans: fact keys pointing at a missing dimension row. Run on BOTH platforms and compare:
--    Teradata only rejects orphans under standard RI; soft RI (REFERENCES WITH NO CHECK OPTION)
--    and tables with no declared FK accept them (verified on 20.00.30.77), so the source can have some.
--    f.<key> IS NOT NULL is load-bearing: a NULL FK never matches a dimension row, so without it
--    every legitimately-optional FK is counted as a dangling reference. Verified on Redshift with a
--    5-row fact (1 true orphan, 2 NULL FKs): the unfiltered form returns 3, the filtered form 1.
SELECT COUNT(*) FROM <fact> f
LEFT JOIN <dim> d ON f.<key> = d.<key>
WHERE f.<key> IS NOT NULL AND d.<key> IS NULL;

-- 1b. NULL FK count, reported SEPARATELY rather than filtered away and forgotten.
--     A NULL FK is legal, but the count changing between source and target is not: more NULLs on
--     the target means the load dropped keys, which is a real defect the orphan check above cannot
--     see because those rows have no dangling reference. Compare source vs target.
SELECT COUNT(*) FROM <fact> WHERE <key> IS NULL;

-- 2. Join-grain aggregate: run on BOTH platforms and compare. This is the one that moves when
--    keys were re-assigned, because the rows regroup even though the totals per table do not.
--    <business_key> must identify exactly one dimension row (the dimension's natural key:
--    unique, non-null, and the same values on both platforms). A descriptive column shared by
--    several rows hides a fact row re-keyed onto another row with the same value.
--    No ORDER BY: the validator sorts the pairs itself before hashing (see *grain digest* below).
SELECT d.<business_key>, COUNT(*) AS rows, SUM(f.<measure>) AS total
FROM <fact> f JOIN <dim> d ON f.<key> = d.<key>
GROUP BY d.<business_key>;
```

**Why `orphans` and `null_fks` are two numbers, not one.** Folding them together gives a check that
cannot be wrong in a useful way: filtering NULLs without recording them hides a load that silently
nulled out keys, and not filtering them reports a healthy table as broken. Both are compared
**source vs target, by direction**. More orphans on the target is a broken or re-keyed load and fails. The same count
is fidelity: a source that already carried dangling keys reproduces them faithfully, so report the
source count as a data-quality flag, not a migration failure. Fewer orphans sets a review flag. A `null_fks` delta is read **by direction** too: more NULLs on the target is key loss and
fails, because those rows have no dangling reference for the orphan check to catch; fewer NULLs sets a
review flag, since whether that is acceptable depends on whether the source column was genuinely
optional — a load that populated previously-empty keys is legitimate, one that invented them is not,
and only a reviewer can tell which. A decrease still fails the edge, through the grain digest —
see *A decrease fails too* below — so the flag explains the failure rather than preventing it.

**The edge-level `match` is derived like this.** Leaving the derivation to the implementer is how
this check keeps breaking in both directions: a generator that tests `orphans == 0` fails a faithful
copy of a source that already carried dangling keys, and one that drops the `null_fks` signal
reports a key-dropping load as a bare grain mismatch with no cause attached. Spell it out.

```
match = (target_orphans <= source_orphans)     # an INCREASE is a broken/re-keyed load -> fail
    AND (source_grain_digest == target_grain_digest)
    AND grain_measures_match
    AND (target_null_fks <= source_null_fks)   # an INCREASE is key loss -> fail
# A DECREASE in either count does not enter match directly; it sets a review flag. It still
# fails the edge through the grain digest or the other count (see "A decrease fails too").
# source_orphans > 0 is reported as a source data-quality flag whatever the target shows.
```

Verified on Redshift Serverless for the orphan leg as well: dimension keys 1–3, source fact
`(1, 2, 9, NULL)`, which has 1 orphan. A faithful target with the same rows gives `match = true` on
that leg, where `orphans == 0` failed it. A re-keyed target `(1, 7, 9, NULL)` has 2 orphans and
fails. Verified on Redshift Serverless with 5-row fact tables whose row counts, measure sums and orphan
counts are identical on both sides: source `null_fks` 1 → target 2 gives `match = false` on the
`null_fks` leg, where the pre-fix form (which excluded `null_fks` entirely) returned `true` on that
leg. Those checks exercised the count legs only.

**A decrease fails too.** With the row set unchanged, a key that stops being NULL either joins a
dimension row or dangles. If it joins, that row enters a grain group, so the grain digest differs;
if it dangles, the orphan count rises. Either way `match` is false, and the same holds for an orphan
repaired to a valid key. Verified on Redshift Serverless against dimension keys 1–3: source keys
`(1, 2, 3, NULL, 1)` → target `(1, 2, 3, 2, 1)` gives `null_fks` 1 → 0 and 0 orphans on both sides,
but grain group `B` goes from 1 row to 2; an orphan `9` repaired to `2` moves group `B` the same way.
So a reviewer who confirms a decrease is a legitimate repair (the source column was optional, and
the keys were populated on purpose) accepts the table by sign-off, recorded in the report. The
automatic `status` stays `fail`. `null_fks` is still the field that says why.

`null_fks` still belongs in the report in both directions — it is the signal a reviewer acts on — but
only an increase enters `match` through this clause (a decrease fails it through the grain digest,
above), and `match` is what reaches table `status` and `confidence_score`. In the schema
the field is `null_fks.increased`, not `null_fks.match`: an equality-shaped name invites an
equality-shaped reading, which is how the non-direction-aware version got written in the first place.

**Where the edges come from.** `inventory.json` records no columns, so read the edges from the
Teradata catalog during validation. Declared FKs, soft RI included, are in `DBC.All_RI_ChildrenV`
(verified: a `REFERENCES WITH NO CHECK OPTION` FK is listed there):

```sql
SELECT TRIM(ChildDB) || '.' || TRIM(ChildTable) || '.' || TRIM(ChildKeyColumn) AS fact_col,
       TRIM(ParentDB) || '.' || TRIM(ParentTable) || '.' || TRIM(ParentKeyColumn) AS dim_col
FROM DBC.All_RI_ChildrenV
WHERE ChildDB = '<db>';
```

Where Teradata has none (common, since TD does not enforce declared FKs either), infer candidates:
a `*_KEY` column whose name is another table's single-column primary index or primary key. On
`BANKING_DW`, which declares no FKs, this returned the 5 fact→dimension edges and nothing else
(verified on 20.00.30.77):

```sql
SELECT TRIM(f.TableName) || '.' || TRIM(f.ColumnName) AS fact_col,
       TRIM(d.TableName) || '.' || TRIM(d.ColumnName) AS dim_col
FROM DBC.ColumnsV f
JOIN DBC.IndicesV d
  ON d.DatabaseName = f.DatabaseName AND d.ColumnName = f.ColumnName
 AND d.TableName <> f.TableName AND d.IndexType IN ('P', 'K', 'Q') AND d.ColumnPosition = 1
WHERE f.DatabaseName = '<db>'
  AND f.ColumnName LIKE '%\_KEY' ESCAPE '\'
  AND NOT EXISTS (SELECT 1 FROM DBC.IndicesV x
                  WHERE x.DatabaseName = d.DatabaseName AND x.TableName = d.TableName
                    AND x.IndexNumber = d.IndexNumber AND x.ColumnPosition > 1);
```

Adapt the suffix to the customer's naming convention (`_ID`, `_SK`, …), have a reviewer confirm
the inferred list before the check runs, and state in the report which edges were inferred
rather than declared.

## `validation_report.json` schema

```json
{
  "tables": [
    {
      "table": "sales.orders",
      "row_count": { "source": 1280344, "target": 1280344, "match": true },
      "aggregates": [
        { "column": "amount", "metric": "SUM", "source": 98123.45, "target": 98123.45, "match": true }
      ],
      "nulls": [
        { "column": "ship_date", "source_nulls": 12, "target_nulls": 12, "match": true }
      ],
      "schema_match": true,
      "sample_match": true,
      "referential_integrity": [
        { "edge": "sales.orders.customer_key -> sales.dim_customer.customer_key",
          "orphans": { "source": 0, "target": 0, "increased": false },
          "null_fks": { "source": 1042, "target": 1042, "increased": false },
          "source_grain_digest": "9f2b1c…", "target_grain_digest": "9f2b1c…",
          "grain_groups": 412, "grain_measures_match": true, "match": true }
      ],
      "status": "pass"
    }
  ],
  "summary": { "total": 1, "passed": 1, "failed": 0, "warnings": 0 },
  "confidence_score": 1.0
}
```

- `summary` counts tables by status: `passed`, `failed` and `warnings` count the tables whose
  `status` is `pass`, `fail` and `warning`, so `total = passed + failed + warnings`.
- `confidence_score` = `passed / total` (0.0–1.0) — the headline migration-quality number for the
  report. A `warning` table is in `total` but not in `passed`, so an unrun check lowers the score.
  When `total` is 0 (no table was validated), emit `null`, not `0.0` or `1.0`: nothing was
  checked, which is neither a failed migration nor a clean one. This is the same rule `reporting.md`
  applies to `pct_automated` on an empty denominator; the report prints the reason beside it.
- `referential_integrity` is an **array keyed by edge**, not a single boolean, because the check is
  per fact→dimension relationship while every other check is per table. A table with four foreign
  keys gets four entries. The table's `status` is `fail` if **any** entry has `match: false`, which
  is what puts `referential_integrity` in the `failures` list above — and since `confidence_score`
  is derived from table `status`, a broken join lowers the headline number rather than being
  recorded somewhere that nothing reads. Emit the array even when empty (`[]`) so a table with no
  modelled relationships is distinguishable from one where the check was never run.
- **Split the two signals — do not fold a float sum into the hash.** Regrouping detection must be
  exact, but per-group measure totals are subject to the `FLOAT_TOLERANCE` rule above, and a hash
  cannot absorb a tolerance. Hashing the measure would report `match: false` on any correctly
  migrated `FLOAT`/`DECIMAL` fact whose sums differ in the last digit — a false alarm on exactly the
  tables that pass the aggregate check. So:
  - `*_grain_digest` = hash over the `(business_key, row_count)` pairs only, **sorted by the
    validator**, not by each engine's `ORDER BY`. A string key sorts differently on the two engines:
    with keys `'a'`, `'Abd'` and `'B'` in a `NOT CASESPECIFIC` column, Teradata returns
    `a, Abd, B` and Redshift returns `Abd, B, a` (both verified), so the same groups would hash in a
    different order. Render the key as text the same way on both sides (trailing blanks trimmed,
    dates as ISO `YYYY-MM-DD`, numbers without padding), then sort the pairs with one byte-wise sort
    in the validator. The key's text and `row_count`, an exact integer, are then compared exactly,
    so byte-equality is the right test and any regrouping changes the digest.
  - per-group measure totals are compared **numerically** under `FLOAT_TOLERANCE`, and their verdict
    is reported as `grain_measures_match` rather than being mixed into the digest.
  - `grain_groups` records how many groups were compared, so a reader can see the comparison was
    not vacuous.

## How failures feed back

- A `fail` table is surfaced in the report with its specific failing checks and the source/target
  values, so the operator can see *what* diverged, not just *that* it did.
- Failures map back to `migration_manifest.json` tables → the operator can **re-migrate just the
  failed tables** (full-load is idempotent: it replaces the rows in one transaction) and re-validate, rather than redoing
  the whole run. See `data-migration-patterns.md`.
- The validation phase pauses as `NEEDS_REVIEW` when any table fails and the diff hasn't been
  accepted — see the HITL gate in `orchestration.md`.

## Security & reliability rules

- **Validate every identifier** (table, column, schema) before inlining it into SQL, with the same
  injection guard as data migration: `^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$`, applied
  to the whole name (an optional `schema.` prefix; empty components such as `a..b` are rejected).
- Use a **read-only** connection on both sides; put a timeout on every query.
- **Encrypt both connections, and fail closed.** Validation reads table data (aggregates and
  sampled rows) from both engines. On Teradata apply the extract-connection rule in
  `data-migration-patterns.md`: `sslmode=VERIFY-FULL` (`REQUIRE` until the CA chain is
  distributable), never the default, which connected in plaintext on a cluster without TLS
  (verified). On Redshift the Data API is HTTPS; a driver connection sets its SSL mode to
  `verify-full` (the ODBC form is the `SSLMode=verify-full` DSN in `bteq-to-rsql.md`). Server side,
  `require_ssl` was `true` on the Serverless eval workgroup; on a provisioned cluster check it in the
  parameter group. If a strict mode fails, enable TLS rather than stepping down.
- Run aggregate/sample checks on a representative column set (keys + key numeric/date columns) —
  validating every column on every row doesn't scale; counts + targeted aggregates + sampling
  give high confidence at reasonable cost.
- To inspect COPY load failures, use the **documented** views only: `SYS_LOAD_ERROR_DETAIL`
  (Serverless + provisioned) or `STL_LOAD_ERRORS` (provisioned). There is no
  `SVL_LOAD_ERRORS` — do not invent system-view names; if unsure, verify against the
  public system-tables reference before citing one.

## See also

- `data-migration-patterns.md` — produces `migration_manifest.json` (source counts, table list) consumed here.
- `reporting.md` — consumes `validation_report.json` (`confidence_score`, per-table status).
- `orchestration.md` — validation's place in the pipeline and its HITL gate.
