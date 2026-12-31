# Common Errors, Edge Cases, and Resolutions

## Redshift-specific errors

- **"number of segments exceeds the max allowed (30)"** — complex joins (e.g.
  MicroStrategy). Remove the full outer join VLDB property; simplify joins.
- **"correlated subquery pattern is not supported"** — flatten nested correlated
  subqueries; rewrite as CTEs or JOINs.
- **Keyword collision** (`syntax error at or near "<word>"`) — write `AS` before every alias and
  double-quote the word. Measured lists are in `conversion-rules.md`: `delta`, `system`, `tag`,
  `raw` and `parallel` fail even after `AS`, and `offset`, `pivot` and `partition` fail as column
  names.
- **`SUBSTR() function is not supported (Hint: use SUBSTRING instead)`** — #1 failure cause;
  replace every `SUBSTR(` with `SUBSTRING(`. It fires on any query over a table column; a
  constant-only `SELECT SUBSTR('…', …)` runs on the leader node and succeeds, so it proves nothing.
- **Window function missing frame** — add explicit frame:
  `SUM(x) OVER (ORDER BY d ROWS UNBOUNDED PRECEDING)`.
- **Derived column order** — Redshift requires a derived column be defined before
  it's referenced in the same SELECT.

```sql
-- Teradata (forward reference allowed)
SELECT pricepaid,
  CASE WHEN discount > 10 THEN 'Yes' ELSE 'No' END discount_flag,
  pricepaid - retailprice AS discount
FROM sales;

-- Redshift (define before use)
SELECT pricepaid,
  pricepaid - retailprice AS discount,
  CASE WHEN discount > 10 THEN 'Yes' ELSE 'No' END discount_flag
FROM sales;
```

## Error classification (route by Redshift error text)

When a converted statement fails `EXPLAIN` (see *Then prove it plans* in `conversion-rules.md`),
classify by the error text before deciding what to do. The classification decides whether the fix is
mechanical, needs the target schema, or is not a conversion problem at all.

| Redshift error text | Category | Action |
|---|---|---|
| `syntax error at or near "<kw>"` | syntax | An unconverted Teradata keyword or construct — find `<kw>` in the rule tables. When `<kw>` is the window function of a `QUALIFY` that directly follows `FROM` (`"RANK"`, `"ROW_NUMBER"` — Redshift names the function, not `QUALIFY`), the relation needs an alias |
| `syntax error at end of input` on a long statement | truncation | The converted text is **incomplete** — a generation cut off mid-statement, not a conversion defect. Regenerate; check the whole statement is present before retrying |
| `function <name>(<types>) does not exist` | undefined_function | Map the function; check the argument **types** in the message — `date_part("unknown", character varying)` means a string column reached a date function and needs `::date` first |
| `relation "<t>" does not exist` | **schema gap** | Not a conversion defect: the table was not converted or not deployed. Route to the DDL backlog; **exclude from the conversion rate**; count separately in the report |
| `column "<c>" does not exist` | **schema gap** | Same. Also check whether a reserved-word column was renamed on the target |
| `column reference "<c>" is ambiguous` | ambiguous_reference | Qualify with the owning alias — **read the target catalog** for which table has `<c>`; qualifying with the first alias is a guess that can pick the wrong table |
| `cannot cast type <a> to <b>` / `CASE types <a> and <b> cannot be matched` | type_mismatch | Cast to a common type using the **real** target column types (`svv_redshift_columns`), not an assumed one |
| `invalid input syntax for integer: "<v>"` | strict_cast | Blank/decimal text into an integer, or a numeric column against a string literal. **Flag** — a data question (Teradata gave 0 / truncated), see `conversion-rules.md` *Type-strictness divergences* |
| `must appear in the GROUP BY clause` / `aggregates not allowed in GROUP BY clause` | group_by | Reshape. If an outer `GROUP BY` references columns that are already aggregates in the inner query, the outer `GROUP BY` is usually redundant — but **confirm each inner branch returns one row** before dropping it |
| `opening multiple cursors from within the same client connection is not allowed` | one_cursor | A design change, not a syntax fix — split the procedure (`stored-procedure-migration.md`) |

Only *syntax*, *undefined_function*, and the mechanical half of *group_by* are fixable without more
information. *ambiguous_reference* and *type_mismatch* need the target schema. *strict_cast* and the
two *schema gap* rows need a human decision — do not loop on them.

## Conversion edge cases (flag for manual review)

- **QUALIFY** — Redshift supports QUALIFY natively; keep as-is, **with or without `GROUP BY`**
  (when QUALIFY directly follows FROM, the FROM relation must have an alias — add one). Both
  engines apply QUALIFY after grouping, so no CTE reshape is needed; a dedupe-then-aggregate
  query is already a derived table in Teradata. The exception is a stored view or macro whose
  QUALIFY window uses a non-grouped column alongside `GROUP BY`: Teradata stores it but every
  execution fails with 3504, so flag it as a source defect — see `conversion-rules.md`.
- **RESET WHEN** (HIGH) — CTE with LAG/SUM grouping.
- **EXPAND ON** (HIGH) — recursive CTE. Not `generate_series()`: it is leader-node-only and fails on table rows.
- **TD_NORMALIZE_OVERLAP** (HIGH) — CTE with LAG/SUM grouping.
- **TD_UNPIVOT** (MEDIUM) — native `UNPIVOT`; both engines drop NULL values by default (see `conversion-rules.md`).
- **NONSEQUENCED temporal** (HIGH) — full rewrite required.
- **ALTER TABLE MODIFY** (HIGH) — not supported; DROP+ADD column or recreate table.
- **Cursors** (HIGH) — prefer set-based rewrites.
- **Triggers** (HIGH) — not supported; rewrite as Lambda/Step Functions/app logic.

### QUALIFY example

```sql
-- Plain QUALIFY: keep as-is — native in Redshift. One restriction: when QUALIFY directly
-- follows FROM, the FROM relation must carry an alias (here: o)
SELECT * FROM orders o
QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_date DESC) = 1;

-- QUALIFY with GROUP BY: keep as-is too — both engines apply QUALIFY after grouping, so the
-- window may use grouping columns and aggregates only (verified: same rows on both)
SELECT customer_id, COUNT(*) AS n_orders FROM orders
GROUP BY customer_id
QUALIFY RANK() OVER (ORDER BY COUNT(*) DESC) <= 10;
```

## Comparison operators

```sql
-- Integer comparison: don't quote integers
WHERE integer_sk > -13            -- (TD allowed '-13')

-- LIKE ANY → OR clauses; LIKE ALL → AND clauses (Redshift rejects both list forms).
-- ALL is AND: an OR port compiles and returns extra rows. See conversion-rules.md for NOT forms.
WHERE (col LIKE 'val1' OR col LIKE 'val2' OR col LIKE 'val3')     -- col LIKE ANY (…)
WHERE (col LIKE 'val1' AND col LIKE 'val2' AND col LIKE 'val3')   -- col LIKE ALL (…)

-- Timezone conversion
CONVERT_TIMEZONE('US/Eastern', col)   -- source must be TIMESTAMP w/o TZ
```

## Data migration challenges

- **Large volumes (100TB+)** — TPT parallel unload; Direct Connect or Snowball by
  bandwidth; Vantage unloads directly to S3.
- **Storage footprint** — Redshift uses 1MB blocks; small tables may grow (expected).
- **Character encoding** — TD often ISO-8859-1, RS default UTF-8; size VARCHARs for
  multibyte; set COPY encoding (UTF8/UTF16/…/ISO88591).

## SCT considerations

- **Handled**: secondary indexes → sort keys; join indexes → materialized views;
  PK/FK as optimizer hints (not enforced).
- **Not handled**: range partitioning (manual timeseries setup), SET-table
  uniqueness (needs dedup logic), TITLE keyword, FALLBACK/JOURNAL (removed).
- Run the SCT assessment report before automated conversion to gauge complexity.
