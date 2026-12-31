# Teradata → Redshift Conversion Rules (77 validated rules)

> AI-facing knowledge: the validated Teradata→Redshift conversion rules the AI applies
> directly when converting DDL / SQL / stored procedures / macros / BTEQ. **These rules ARE
> the source of truth** — the skill ships no converter; the AI applies them at conversion time
> and reasons from them to fix Redshift errors and handle the manual-rewrite long tail below.

Validated across 518 test cases (94.6% pass rate on the source corpus).

## Critical rules by impact

| Priority | Rule | Impact |
|----------|------|--------|
| 1 | SUBSTR → SUBSTRING | #1 failure cause (64% of TPC-DS failures) |
| 2 | Keyword identifiers | Always write `AS` before an alias; double-quote `delta`, `system`, `tag`, `raw`, … and keyword column names (measured lists below) |
| 3 | Column alias in ROLLUP | Use the underlying column name (or position), never the alias |
| 4 | MERGE INTO alias | Redshift MERGE allows **no target alias** (source alias only) — drop it and qualify with the table name |
| 5 | NULL (TYPE) → NULL::TYPE | Common in MDM views |
| 6 | `a MOD b` → `a % b` | Redshift has no infix `MOD` (syntax error); `MOD(a, b)` is native on both, keep it |
| 7 | CASCADE CONSTRAINTS → CASCADE | DDL simplification |
| 8 | STRTOK → `NULLIF(REGEXP_SUBSTR(s, '[^<delims>]+', 1, n), '')` | Tokenizer, **not** `SPLIT_PART` (row below) |
| 9 | UPDATE table alias | Remove alias from target (RS cannot alias UPDATE target) |
| 10 | QUANTILE(n, col) → `(RANK() OVER (ORDER BY col ASC NULLS FIRST) - 1) * n / COUNT(*) OVER ()` | Rank-based, **not** `NTILE` (row below) |

## SQL function replacements

| Teradata | Redshift | Notes |
|----------|----------|-------|
| SEL | SELECT | Statement shorthand |
| ZEROIFNULL(x) | COALESCE(x, 0) | Null handling |
| NULLIFZERO(x) | NULLIF(x, 0) | Null handling |
| CHARACTERS(x) | LENGTH(x) | String length |
| INDEX(str, sub) | STRPOS(str, sub) | String position |
| SUBSTR(x, y, z) | SUBSTRING(x, y, z) | **Critical** — fails on any table column: `SUBSTR() function is not supported (Hint: use SUBSTRING instead)`, in `SELECT`, `WHERE` and CTAS alike. Don't test the rule on a constant: `SELECT SUBSTR('abcdef', 2, 3)` runs on the leader node and succeeds. `SUBSTRING` keeps Teradata's result for a start of 0 or below — verified, Redshift `SUBSTRING` on a column and Teradata `SUBSTR` both give `(s, 0, 3)` → `'ab'` and `(s, -1, 3)` → `'a'` |
| CSUM(col, order) | SUM(col) OVER (ORDER BY order ROWS UNBOUNDED PRECEDING) | Cumulative sum |
| MAVG(col, n, order) | `AVG(CAST(col AS DOUBLE PRECISION)) OVER (ORDER BY order ROWS BETWEEN n-1 PRECEDING AND CURRENT ROW)` | Moving average. **Cast an integer column:** Teradata `MAVG` returns `FLOAT`, while Redshift `AVG` over an integer column truncates. Verified with values 1, 2, 4 and n = 2: `MAVG` gives 1.0, 1.5, 3.0; uncast `AVG(col) OVER (…)` gives 1, 1, 3 with no error |
| `a MOD b` (infix) | `a % b`, or `MOD(a, b)` | Redshift rejects infix `MOD` (`SELECT 7 MOD 3` is a syntax error). The function form `MOD(a, b)` exists on both engines, so keep it as-is. Results agree for negatives (`-7 MOD 3` = `-1`) and decimals (`7.5 MOD 2` = `1.5`) (verified on both) |
| STRTOK(s, delims, n) | `NULLIF(REGEXP_SUBSTR(s, '[^<delims>]+', 1, n), '')`: every character of `delims` goes into the bracket class; escape `]`, `^`, `-` and `\` | **Not `SPLIT_PART`.** `STRTOK` treats `delims` as a *set* of single characters and skips empty tokens. `SPLIT_PART` splits on the whole string and counts empty fields. So they differ even with a one-character delimiter: `STRTOK('a,,c', ',', 2)` = `c`, `SPLIT_PART` = `''`; a leading delimiter shifts every token. Measured on 12 cases (TD 20.00.30.77 vs Serverless): `SPLIT_PART` matched 3, the rewrite 11. The one miss is an all-delimiter input at token 1 (TD `''`, rewrite `NULL`). Out of range gives `NULL` on both. A delimiter that is not a literal (column or variable) cannot be put into the class safely, so flag it |
| QUANTILE(n, col) | `(RANK() OVER (ORDER BY col ASC NULLS FIRST) - 1) * n / COUNT(*) OVER ()` (integer division; add `PARTITION BY` for a `GROUP BY` query, in both windows) | **Not `NTILE(n) - 1`.** `QUANTILE` is rank-based: tied values share a bucket, and the bucket is `floor((rank - 1) * n / N)`. `NTILE` deals rows out by position, so it splits ties across buckets and puts any remainder in the earliest ones. Measured on 5 fixtures (ties, N not a multiple of n, NULLs): `NTILE(4)-1` matched Teradata on 1, the rank form on all 5 (TD 20.00.30.77 vs Serverless). **Direction is inverted:** plain `QUANTILE(n, col)`, and `col DESC`, give the lowest values bucket 0, with NULLs first. Explicit `col ASC` gives the *highest* values bucket 0, so use `ORDER BY col DESC NULLS LAST` for it |
| YEAR(x) / MONTH(x) | EXTRACT(YEAR FROM x) / EXTRACT(MONTH FROM x) | If `x` is a string column, cast first (`x::date`) — Redshift has no `date_part(text)` signature |
| OREPLACE(s, search, repl) | REPLACE(s, search, repl) | Direct — **3-arg form only** |
| OREPLACE(s, search) — 2-arg | REPLACE(s, search, '') | **Not direct.** Teradata's 2-arg form *deletes* every occurrence; Redshift `REPLACE` requires all three arguments, so a literal port emits an invalid call. Verified on TD 20.00.30.77: `OREPLACE('a,b,c', ',')` → `abc`, identical to `OREPLACE('a,b,c', ',', '')` |
| INSTR(s, sub [, pos [, occ]]) | STRPOS(s, sub) | **Approximate** — `STRPOS` has no position/occurrence args. Convert the 2-arg form directly; **flag** the 3-/4-arg form rather than silently dropping the arguments |
| RANK(col [ASC\|DESC]) | RANK() OVER (ORDER BY col [ASC\|DESC]) | Teradata ordered-analytic shorthand — the sort lives *inside* the function. Invalid in Redshift (its `RANK()` takes no arguments). **A bare `RANK(col)` defaults to `DESC`**: convert it to `RANK() OVER (ORDER BY col DESC)`. On a nullable `col` add `NULLS LAST` to the `DESC` (or `NULLS FIRST` to an `ASC`) key: Teradata ranks the NULL row last on `DESC`, Redshift first. Verified on TD 20.00.30.77 and Redshift Serverless with values 10, 30, 20, NULL: TD `RANK(v)` = `RANK(v DESC)` = 3, 1, 2, 4; RS `RANK() OVER (ORDER BY v DESC)` = 4, 2, 3, **1**; with `NULLS LAST` = 3, 1, 2, 4. **`RANK` only**: `ROW_NUMBER(col DESC)` and `DENSE_RANK(col DESC)` are not valid Teradata (3706 *Invalid Row_Number specification*), so they cannot appear in source |

## Statement transformations

| Teradata | Redshift | Notes |
|----------|----------|-------|
| CREATE VOLATILE TABLE | CREATE TEMP TABLE | Remove ON COMMIT PRESERVE ROWS. **No `AUTO` options on a TEMP table:** `DISTSTYLE AUTO`, `SORTKEY AUTO` and `ENCODE AUTO` are each rejected there (verified). Omit them, or write an explicit `DISTKEY`/`DISTSTYLE EVEN`/`SORTKEY` and column encodings |
| COLLECT STATISTICS | ANALYZE | Statistics gathering |
| LOCKING table FOR ACCESS | (remove) | Redshift uses MVCC |
| HASHROW/HASHBUCKET | (remove); if a row fingerprint is needed → `MD5(NVL(a::VARCHAR,'') \|\| …)` | No exact RS equivalent — MD5 values **differ** from TD HASHROW (different algorithms); use only as a within-Redshift fingerprint, not to match TD values |
| (expr)(TYPE) | CAST(expr AS TYPE) | Inline type cast |
| DELETE FROM t ALL | DELETE FROM t | Remove ALL keyword |
| MERGE INTO t alias USING | MERGE INTO t USING … (drop the target alias; rewrite alias refs to `t`) | RS MERGE supports a **source** alias only — target alias (bare or AS) is a syntax error |
| NULL (TYPE) | NULL::TYPE | Typed NULL cast |
| SET QUERY_BAND | -- comment out | Use SET query_group instead |
| UPDATE t alias SET alias.col | UPDATE t SET col | RS cannot alias UPDATE target |
| RENAME TABLE t1 TO t2 | ALTER TABLE t1 RENAME TO t2 | DDL syntax |
| CREATE INDEX | (remove) | Not supported in RS |

## Clause handling

| Teradata | Redshift | Notes |
|----------|----------|-------|
| `CURRENT_DATE` / `CURRENT_TIMESTAMP` / `CURRENT_TIME` | Same names on RS, **but** confirm the source clock first — see note below | **Timezone divergence.** RS runs **UTC**; TD `CURRENT_DATE` resolves against the **DBS system clock**, which on customer boxes is usually local time. Session `SET TIME ZONE` on TD changes only the offset label, not the date (verified live), so the source *server* clock is what matters. Nightly ETL date-boundary logic (`WHERE dt = CURRENT_DATE`) can shift by up to a working day with no error. Capture the source clock during discovery, then either `ALTER USER … SET timezone` on the target or wrap with `CONVERT_TIMEZONE` |
| date + INTERVAL 'N' DAY | DATEADD(day, N, date) | Date arithmetic |
| ADD_MONTHS(date, n) | DATEADD(month, n, date) | Month arithmetic. **Not** Redshift's own `ADD_MONTHS`: it moves a month-end input to month-end (`2023-02-28` + 1 → `2023-03-31`), Teradata keeps the day (`2023-03-28`). Verified live: `DATEADD` matched Teradata on all 3,655 cases (every day of 2023–2024 at offsets −13, −1, 1, 2, 12); Redshift `ADD_MONTHS` differed on 37, every one a month-end input |
| (CASESPECIFIC) | (remove) | RS default is case-sensitive |
| col (NOT CASESPECIFIC) | column/DB `COLLATE CASE_INSENSITIVE` (**preferred**); `UPPER(col)` only as an ad-hoc fallback | RS supports case-insensitive collation. TD default is NOT CASESPECIFIC in session mode → affects **most** TD columns; set collation at CREATE time to keep join/filter semantics + sargability (UPPER() kills sortkey use) |
| `col (FORMAT 'fmt')`, `CAST(x AS <type> FORMAT 'fmt')` | Depends on where the value goes (*`FORMAT` phrases* below): **drop** it where the value stays typed; `TO_CHAR(col, '<mapped fmt>')` only where text is the output; `TO_DATE(s, '<mapped fmt>', TRUE)` / `TO_TIMESTAMP(s, '<mapped fmt>', TRUE)` to parse a string | **Not** `TO_CHAR(col, 'fmt')` with the format copied: `FORMAT` does not change the type (verified, a `DATE` with a `FORMAT` comes back as a `DATE`), and the two engines' format codes differ — Teradata `HH` is 24-hour, Redshift `HH` is 12-hour |
| col (TITLE 'title') | col AS "title" | Column alias |
| SELECT TOP N | SELECT ... LIMIT N | Move to end of query. **Applies to the bare form only** — see the two variants below |
| SELECT TOP n PERCENT | `ROW_NUMBER()` + `COUNT(*) OVER ()` with a `CEIL` cutoff (below) | **Not** `LIMIT n`, and **not** `PERCENT_RANK`/`NTILE` either. TD returns n% of the result set: measured live, `TOP 10 PERCENT` on a 50,000-row table returned **5,000** rows where `LIMIT 10` returns 10 — plausible output, silently wrong. TD rounds **up**: verified on 20.00.30.77, 11 rows at `TOP 10 PERCENT` → **2** rows (`CEIL(1.1)`, not 1), 20 rows at `TOP 33 PERCENT` → **7** (`CEIL(6.6)`) |
| SELECT TOP n WITH TIES | `FROM <rel> x QUALIFY RANK() OVER (ORDER BY …) <= n ORDER BY …` — the **alias is part of the rewrite**, not decoration, and so is the outer `ORDER BY` | **Not** `LIMIT n`. TD includes every row tied at the cutoff: measured live, `TOP 5 WITH TIES` returned **7,180** rows where `LIMIT 5` returns 5. The `ORDER BY` must be carried into the window **and** repeated on the outer statement: `QUALIFY` is a filter, so the window decides which rows survive but not their order (measured on Redshift, the same 5 surviving rows came back as `8,2,4,5,3` without the outer `ORDER BY` and `8,2,4,3,5` with it). Emit the FROM alias or Redshift rejects the statement outright — verified live: `SELECT * FROM t QUALIFY RANK() OVER (ORDER BY c DESC) <= 5` → `syntax error at or near "RANK"`, while `FROM t x` returns **7** rows on an 8-row table with 3 tied at the cutoff (`LIMIT 5` returns 5). Same restriction as the `QUALIFY` row below |
| QUALIFY ... | **keep as-is**, with or without `GROUP BY` — Redshift supports QUALIFY natively; if QUALIFY directly follows FROM, the FROM relation **must have an alias** (`FROM t x QUALIFY …`) | **No CTE reshape for `GROUP BY` either.** Teradata evaluates QUALIFY *after* GROUP BY, as Redshift does, so a grouped query's window may use only grouping columns and aggregates on both engines: `GROUP BY k QUALIFY RANK() OVER (ORDER BY SUM(amt) DESC) <= 3` returns the same rows on both. **A window on a non-grouped column is a broken source object, not a construct to port** — see the manual-rewrite row *QUALIFY on a non-grouped column with GROUP BY*. Dedupe-*then*-aggregate is written in Teradata as a derived table with the QUALIFY inside; keep that shape too, adding the alias inside the derived table and `NULLS LAST`/`NULLS FIRST` on a nullable window key — verified on both engines: a `ts DESC` key with one NULL kept a different row per group on Redshift until `NULLS LAST` was added |
| `col LIKE ANY ('p1', 'p2', …)` / `col LIKE ALL (…)` | `LIKE ANY` → `(col LIKE 'p1' OR col LIKE 'p2' …)`; `LIKE ALL` → `(col LIKE 'p1' AND col LIKE 'p2' …)`; `NOT LIKE ALL` → `NOT LIKE` joined by `AND`; `NOT LIKE ANY` → `NOT LIKE` joined by `OR` | Redshift rejects the list forms (`syntax error at or near ","`). **`ALL` is AND, not OR** — an OR port of `LIKE ALL` compiles and returns extra rows. The `NOT` forms are quantified, not negated: `NOT LIKE ANY` means "fails at least one pattern", which is not `NOT (… LIKE ANY …)`. Verified on TD 20.00.30.77: `'abc' LIKE ALL ('a%', '%c')` true, `('a%', '%x')` false; `'abc' NOT LIKE ANY ('a%', '%y')` true, `('a%', '%c')` false |
| SAMPLE n | ORDER BY RANDOM() LIMIT n | RS has no `TABLESAMPLE`; use random-order + LIMIT |
| `ORDER BY <nullable col>` | Add explicit `NULLS FIRST` on ASC (and `NULLS LAST` on DESC) to preserve source ordering | **Default null placement differs.** TD ASC puts NULLs **first**; RS ASC puts them **last**. No error — the row *order* changes, so any `ORDER BY … LIMIT`/`TOP` over a nullable column silently returns a different row set. Verified live on a column with 10,028 NULLs of 287,514 rows. `DESC` is the mirror image: TD puts NULLs **last**, RS **first** (verified on both engines), so a descending `TOP`/`LIMIT` or `ROW_NUMBER()` without `NULLS LAST` ranks the NULL rows first |

**`TOP n PERCENT` — the exact rewrite.** `PERCENT_RANK` and `NTILE` both drift from TD's row count:
`PERCENT_RANK() = (rank-1)/(N-1)` is off at the boundary, and `NTILE(100)` only yields 100 even
buckets when `N >= 100`, so on a small result set `<= n` buckets is not n% of rows. Count-based is
exact, and matches TD's round-up:

```sql
WITH ranked AS (
  SELECT src.*,
         ROW_NUMBER() OVER (ORDER BY <the source ORDER BY>) AS rn,
         COUNT(*)     OVER ()                              AS total
  FROM   <src> src
)
SELECT <the source column list>          -- NOT SELECT *
FROM   ranked
WHERE  rn <= CEIL(<n> / 100.0 * total)
ORDER  BY rn;                            -- carry the source order out of the CTE
```

`/ 100.0` keeps the division in floating point (integer division would floor it to 0 for any
`n < 100`), and `CEIL` reproduces TD rounding up. Two things that are easy to get wrong and both
produce a plausible, silently different result:

- **Project the source columns explicitly.** `SELECT *` from the CTE leaks `rn` and `total` into the
  result, so the converted query has two more columns than the source `TOP n PERCENT` returned. That
  breaks `INSERT … SELECT` and anything reading by column position.
- **Keep the `ORDER BY` on the outer `SELECT` too.** The window's `ORDER BY` decides *which* rows
  survive, not what order they come back in: `WHERE rn <= …` is a filter, and a filtered Redshift
  result has no guaranteed order. A TD `SELECT TOP n PERCENT … ORDER BY x` returns rows *in* that
  order, so anything reading by position — a report, an `INSERT … SELECT` — sees a plausible,
  differently-ordered result. `ORDER BY rn` restores it, and is harmless in the no-`ORDER BY` case
  below where `rn` is arbitrary anyway.
- **Carry the source `ORDER BY` into the window unchanged**, including any `NULLS FIRST`/`NULLS LAST`
  the row below requires — otherwise the cutoff selects a different row set even when the count is
  right.
- **If the source has no `ORDER BY`, use `ROW_NUMBER() OVER ()`.** `SELECT TOP n PERCENT` is valid
  Teradata without an `ORDER BY` — verified on 20.00.30.77, it returns an arbitrary n% — so the
  `<the source ORDER BY>` placeholder can legitimately be empty, and `ROW_NUMBER() OVER (ORDER BY )`
  is a syntax error. The bare `OVER ()` form is accepted by Redshift (verified) and matches the
  source's "any n% of rows" semantics. Do **not** invent an `ORDER BY` to fill the gap: that imposes
  a determinism the source never had and makes two runs of the migrated query disagree with two runs
  of the original in different ways.

**`FORMAT` phrases — what to emit.** A Teradata `FORMAT` is a display attribute, not a type.
Verified on 20.00.30.77: `SELECT d (FORMAT 'YYYY-MM-DD')` returns a `DATE` to `teradatasql`, and a
CTAS keeps the column a `DATE`. The format shapes casts to text (verified) and BTEQ field-mode
output (BTEQ docs), nothing else. So the port depends on where the value goes:

| Where the `FORMAT` is | What it does on Teradata | Redshift |
|---|---|---|
| Select list, CTAS, `INSERT … SELECT`, view column | nothing to the value or its type | **drop it**. Use `TO_CHAR` only when the statement's output is text a person or a file reads (a BTEQ `.EXPORT REPORT`, see `bteq-to-rsql.md`) |
| Cast to text: `CAST(CAST(d AS FORMAT 'fmt') AS CHAR(n))`, or a cast/concatenation of a column whose DDL has a `FORMAT` | renders the value with that format; a bare cast uses the **column's** DDL format (verified: a column declared `DATE FORMAT 'DD/MM/YYYY'` casts to `'31/12/2023'`), or the system default, `YY/MM/DD` on a stock system | `TO_CHAR(d, '<mapped fmt>')`. When you strip a DDL `DATE FORMAT` (*Clauses to strip*), find the casts of that column to text in views and scripts and port each one with the column's format |
| Parse text: `CAST(s AS DATE FORMAT 'fmt')`, `CAST(s AS TIMESTAMP(n) FORMAT 'fmt')` | parses `s` with the format; an impossible date fails with 2665 *Invalid date* (verified) | `TO_DATE(s, '<mapped fmt>', TRUE)`, `TO_TIMESTAMP(s, '<mapped fmt>', TRUE)`. **Always pass `TRUE`**: without it Redshift rolls an impossible date forward with no error (verified: `TO_DATE('2023-02-29', 'YYYY-MM-DD')` returns `2023-03-01`, `'2023-13-45'` returns `2024-02-14`, and `TO_TIMESTAMP` does the same); with `TRUE` both fail. `TO_TIMESTAMP` returns `TIMESTAMPTZ`, so cast it `::TIMESTAMP` where the source type was `TIMESTAMP` |

Map the format **code by code**; several letters mean different things. Each pair below was rendered
on both engines (Teradata 20.00.30.77, Redshift Serverless) from the same value:

| Teradata | Renders | Redshift |
|---|---|---|
| `YYYY`, `YY`, `MM`, `DD`, `MI`, `SS`, and literal `-` `/` `.` `:` `,` | same | same |
| `HH` (no `T` in the format) | **24-hour**: `15` | **`HH24`**. Redshift `HH` is 12-hour and renders `03` |
| `HH` … `T` | 12-hour plus `AM`/`PM`: `03:04:05 PM` | `HH12` … `AM` (`HH12:MI:SS AM` → `03:04:05 PM`) |
| `MMM` | `Jan` | **`Mon`**. Redshift renders `MMM` as `01M` |
| `MMMM` | `January` | `FMMonth`. Plain `Month` pads to 9 characters |
| `EEE` | `Sun` | `Dy` |
| `EEEE` | `Sunday` | `FMDay`. Redshift prints `EEEE` literally; plain `Day` pads to 9 |
| `B` | one blank | a space. Redshift prints `B` literally |
| Numeric `9` / `Z` (`ZZZ,ZZ9.99`, `9(6).99`) | `9` always prints a digit, `Z` drops a leading zero: `1,234.50`, `001234.50` | `0` / `9`, with an `FM` prefix: `FM999,990.00` → `1,234.50`, `FM000000.00` → `001234.50`. Expand `9(6)` to six characters. Without `FM`, Redshift adds a leading sign position |

A code not in this table: render it on both engines before you rely on a mapping.

## Identifiers that collide with Redshift keywords

Measured on Teradata 20.00.30.77 and Redshift Serverless: 180 words, including the whole Redshift
reserved-word list, each tried unquoted as a column alias with `AS`, as a
bare alias, as a column reference, and as a `CREATE TABLE` column name. Rule 2 is the complete set
of 62 Redshift grammar keywords that fail even after `AS` (from the Redshift parser; every one
re-tested on both engines). Rules 1, 3 and 4 list only words that Teradata accepts unquoted. A word
that Teradata reserves itself (`user`, `year`, `month`,
`value`, `type`, `result`, `returns`, `interval`, `position`, `trim`, `default`, `session`, …)
appears in valid source only in double quotes. Keep those quotes when you convert.

1. **Always write `AS` before a column alias.** Redshift rejects many bare keyword aliases that
   Teradata accepts, for example `SELECT x offset`, `x action`, `x backup`, `x pivot`, `x partition`,
   `x sysdate` and `x true` (35 words in total, plus the list in rule 2). Once `AS` is written, all
   of them are accepted except the rule 2 list.
2. **Double-quote these in every position.** Redshift rejects them unquoted even after `AS`, as a
   bare alias, as a column reference and even qualified as `t.x`:

   ```
   delta, system, tag, raw, parallel, credentials, encryption, encrypt, permissions, aes128,
   aes256, allowoverwrite, az64, blanksasnull, bytedict, defrag, delta32k, emptyasnull, lzo,
   mostly8, mostly16, mostly32, readratio, rejectlog, tdes, text255, text32k, absolutepath,
   acceptanydate, addquotes, catalog_role, commitinterval, databases, delimiters, explicit_ids,
   fillrecord, fixedwidth, fwbinary, identity, ignoreblanklines, ignoreheader, indexcat, maxerror,
   maxrows, open, percent, queryid, rebuildcat, recordseparator, restore, result_offload, roundec,
   rowids, runlength, snapshot, subdir, systables, top, trimblanks, unload, verify, within
   ```

   `queryid` deserves a look in any Teradata DBQL-derived table, where it is a common column name.
   Six of these (`identity`, `open`, `percent`, `restore`, `snapshot`, `top`) are also reserved on
   Teradata, so valid source already has them quoted: keep the quotes.

3. **Double-quote these as column names, both in the DDL and in every unqualified reference.**
   Unquoted, `CREATE TABLE t (offset INT)` fails with a syntax error. The words are: `offset`,
   `partition`, `pivot`, `unpivot`, `nulls`, `ilike`, `similar`, `isnull`, `notnull`, `analyze`,
   `analyse`, `enable`, `disable`, `ignore`, `freeze`, `verbose`, `collate`, `deferrable`,
   `initially`, `placing`, `recover`, `resort`, `respect`, `unnest`, `lun`, `luns`, `datashare`,
   `datashares`, `seed_txn`, and the rule 4 words. (`datashare`, `datashares` and `seed_txn` work
   after `AS` but fail as a bare alias and as an unquoted column reference.)
4. **Silent: `sysdate`, `localtime`, `localtimestamp`, `session_user`, `current_user_id`,
   `current_namespace`, `current_aws_account`, `true`, `false`.** A column with one of these names
   has to be created quoted. After that, an **unquoted, unqualified reference returns the Redshift function or constant instead of the column, and no
   error is raised.** Test case: a derived table whose `sysdate` column holds 42. `SELECT sysdate
   FROM …` returns 42 on Teradata and the current timestamp on Redshift. `"sysdate"` and `d.sysdate`
   both return 42, so quote or qualify every reference. The same mistake in a predicate returns
   wrong rows with no error: `WHERE sysdate = DATE '2026-09-01'` matched 1 row on Teradata and 0 on
   Redshift.
5. **System column names cannot be Redshift column names, even quoted:** `oid`, `tableoid`, `xmin`,
   `xmax`, `cmin`, `cmax`, `ctid`, `insertxid`, `deletexid`, `redcatuniqueid` (`column name "<name>" conflicts with a
   system column name`, verified for each; `rowid` is accepted). Rename the column and record the
   rename in `manual_review.json`.

`condition` and `output` passed as an alias (with and without `AS`) and as a DDL column name.
Quoting a lowercase identifier that does not need it causes no harm.

## DDL conversion

### Clauses to strip (Teradata-specific, no RS equivalent)

| Clause | Action |
|--------|--------|
| FALLBACK / NO FALLBACK | Remove (RS has automatic RA3/S3 redundancy) |
| NO BEFORE JOURNAL / NO AFTER JOURNAL | Remove |
| CHECKSUM = DEFAULT | Remove |
| MERGEBLOCKRATIO = n / DEFAULT MERGEBLOCKRATIO | Remove |
| CHARACTER SET x | Remove (RS default is UTF-8) |
| DATE FORMAT 'fmt' | Remove, then port any cast of that column to text with its format (*`FORMAT` phrases* above) |
| WITH DATA | Remove (not needed in RS CTAS) |

### Table type conversion

| Teradata | Redshift | Notes |
|----------|----------|-------|
| CREATE SET TABLE | CREATE TABLE | **Silent divergence — always flag, no exceptions.** TD rejects duplicate rows at insert; RS keeps them. Add dedup on load (`ROW_NUMBER()`/staging) and log the table in `manual_review.json` even though the DDL converts cleanly. **Flag even when the table also has a `UNIQUE PRIMARY INDEX`** — "the source can't have duplicates" is true and irrelevant: the *target* enforces neither SET nor UNIQUE, so the risk lives in every future load and ETL run, not in today's source data |
| CREATE MULTISET TABLE | CREATE TABLE | Direct replacement — genuinely a no-op, do **not** flag. The asymmetry with SET is the point |
| CREATE VOLATILE TABLE | CREATE TEMP TABLE | Remove ON COMMIT PRESERVE ROWS. **No `AUTO` options on a TEMP table:** `DISTSTYLE AUTO`, `SORTKEY AUTO` and `ENCODE AUTO` are each rejected there (verified). Omit them, or write an explicit `DISTKEY`/`DISTSTYLE EVEN`/`SORTKEY` and column encodings |

### Index and key conversion

| Teradata | Redshift | Notes |
|----------|----------|-------|
| UNIQUE PRIMARY INDEX (col) | DISTKEY(col) | **Silent divergence — always flag.** RS does not enforce uniqueness (PK/UNIQUE are informational only). Declare the constraint for the optimizer, enforce in the load/ETL, and log it. Same for USI and UNIQUE constraints |
| PRIMARY INDEX (col) | DISTKEY(col) | Single column only |
| PRIMARY INDEX (col1, col2) | DISTSTYLE EVEN | Deterministic default: multi-col PI has no single-col equivalent. The optimization pass (`architecture-mapping.md`) may upgrade to DISTKEY on the highest-cardinality join col |
| PARTITION BY RANGE_N(col) | SORTKEY(col) | Range partition → sort key |
| Secondary Index | SORTKEY (partial) | Consider as additional sort key |
| Join Index | Materialized View | Use CREATE MATERIALIZED VIEW |
| CREATE INDEX | Remove | Not supported in RS |

### Compression and encoding

Pick the encoding from the **target** column type, not from the `COMPRESS` clause alone —
Redshift rejects an encoding the type does not support (`invalid encoding type specified for
column`) at `CREATE TABLE`:

| Teradata | Redshift |
|----------|----------|
| COMPRESS ('val1','val2') | `ENCODE bytedict` — except where the target type rejects it: `VARBYTE` (from `BYTE`/`VARBYTE`/`BLOB`) → `zstd`; `BOOLEAN` (a flag column you chose to retype; Teradata has no `BOOLEAN` column) → `runlength` or `zstd` |
| COMPRESS (no values) | By target type: `az64` for `SMALLINT`/`INTEGER`/`BIGINT`/`DECIMAL`/`DATE`/`TIME`/`TIMESTAMP`/`TIMESTAMPTZ`; `lzo` or `zstd` for `CHAR`/`VARCHAR` (per the width rule below); `zstd` for `REAL`/`DOUBLE PRECISION`/`VARBYTE`; `runlength` or `zstd` for `BOOLEAN`. Or omit the column `ENCODE` and write table-level `ENCODE AUTO` |

Verified live: `az64` is rejected on `CHAR`, `VARCHAR`, `BOOLEAN`, `REAL`, `DOUBLE PRECISION` and
`VARBYTE`; `bytedict` on `BOOLEAN` and `VARBYTE`; `lzo` on `REAL`, `DOUBLE PRECISION` and `BOOLEAN`.
`BOOLEAN` accepts `runlength`, `zstd` and `raw`. Redshift adds encodings and widens their type
support over time, so before emitting a column `ENCODE`, check the type in the
[compression encodings](https://docs.aws.amazon.com/redshift/latest/dg/c_Compression_encodings.html)
table. If you can't check it, omit the column encodings and use table-level `ENCODE AUTO`.

Recommended encodings: CHAR/VARCHAR <250 → LZO; 250+ → ZSTD; DATE/TIMESTAMP/INT/
NUMERIC → AZ64; DOUBLE/FLOAT → ZSTD; first sort-key column → RAW. Use `ENCODE AUTO`
/ `DISTSTYLE AUTO` / `SORTKEY AUTO` when unsure — Redshift will optimize — on permanent tables only:
a `TEMP` table rejects all three (see `CREATE VOLATILE TABLE` above). `ENCODE AUTO` is a
**table** option (`CREATE TABLE … (…) ENCODE AUTO`); on a column it is a syntax error. A table with
any explicit column `ENCODE` is no longer automatic unless it also carries table-level `ENCODE AUTO`
(verified: `svv_table_info.encoded` reads `Y` rather than `Y, AUTO(ENCODE)`).

## Constructs requiring manual rewrite (no deterministic mapping)

These have **no direct Redshift equivalent** — flag them for review and apply the suggested
structural rewrite rather than a mechanical substitution. Confidence should drop when they appear,
and each should land in the `manual_review.json` backlog (see `reporting.md`) with its location.

| Teradata construct | Suggested Redshift rewrite |
|--------------------|----------------------------|
| `QUALIFY` on a **non-grouped column** with `GROUP BY` (e.g. `QUALIFY ROW_NUMBER() OVER (PARTITION BY acct ORDER BY ts DESC) = 1` in a grouped query, before or after the `GROUP BY`) | **Broken on the source — flag it as a source defect.** Teradata stores such a view or macro (`CREATE` succeeds) but every execution fails with 3504 *Selected non-aggregate values must be part of the associated group*, in either clause order; a procedure containing it does not compile (5526). Verified on 20.00.30.77. Porting it as-is fails on Redshift too. The evident intent is dedupe-then-aggregate: emit the derived-table form (QUALIFY inside a derived table, `GROUP BY` outside; below), put it in `manual_review.json` with the 3504 evidence, and have the owner confirm the intent. Check `DBC.DBQLogTbl` for `ErrorCode = 3504` on the object: it tells you whether anyone has been running it |
| `SAMPLE n` | `ORDER BY RANDOM() LIMIT n` (Redshift has no `TABLESAMPLE`). |
| `RESET WHEN` | Windowed running calc with a grouping key (LAG/SUM over a partition that restarts on the condition). |
| `EXPAND ON <period>` | Expand the period with a recursive CTE that generates the offsets (`WITH RECURSIVE s (n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM s WHERE n < <max>)`), joined to the rows. **Not `generate_series()`:** it runs only on the leader node and fails on any table rows (`Specified types or functions … not supported on Redshift tables`, verified). |
| `TD_NORMALIZE_OVERLAP` | CTE using LAG/SUM grouping to merge overlapping periods. |
| `TD_UNPIVOT` | Native `UNPIVOT`: `SELECT * FROM (SELECT id, q1, q2 FROM t) UNPIVOT (v FOR quarter IN (q1, q2))`. **NULLs:** `TD_UNPIVOT` drops NULL values by default and keeps them with `INCLUDE_NULLS('Yes')`; Redshift `UNPIVOT` also excludes NULLs by default and keeps them with `UNPIVOT INCLUDE NULLS` (all verified). A `UNION ALL` or `CROSS JOIN … CASE` rewrite keeps the NULL rows, so it silently returns extra rows for the default form. |
| `NONSEQUENCED` (temporal) | No RS equivalent — rewrite the temporal semantics explicitly. See `temporal-tables.md`. |
| Temporal tables (`AS VALIDTIME`, `AS TRANSACTIONTIME`), temporal qualifiers, temporal DML | No RS equivalent — SCD Type 2 columns + explicit predicates + explicit `MERGE`. **Also rewrite queries that contain no temporal syntax**: Teradata implicitly scopes them to currently-valid rows. See `temporal-tables.md`. |
| `ALTER TABLE … MODIFY` | Not supported — `DROP`/re-`CREATE` the column or table. |
| `PERIOD(...)` type | Split into two columns (see `data-type-mapping.md`). |
| Cursors / triggers / join indexes | Set-based rewrite / Lambda+Step Functions / Materialized View (see `stored-procedure-migration.md`, `architecture-mapping.md`). |

### Type-strictness divergences (flag — do not guess)

Redshift is stricter than Teradata about types, and the failures are **plan-time**, so `EXPLAIN`
surfaces them. The tempting one-line fixes each change the query's meaning, which is why these flag:

| Construct | What differs | Do this |
|---|---|---|
| String → integer cast of blank or decimal text (`CAST('' AS INT)`, `CAST(' ' AS INT)`, `CAST('12.7' AS INT)`) | **Teradata returns 0 for blank/empty and truncates `'12.7'` → 12** (verified live). Redshift rejects both (`invalid input syntax for integer`). Genuinely alphanumeric input (`'1A'`) fails on **both** engines (TD 2620), so the divergence is narrower than "non-numeric" | A guard such as `CASE WHEN TRIM(col) ~ '^-?[0-9]+$' THEN col::int ELSE NULL END` makes Redshift *plan* — but it turns blanks into **NULL** where Teradata produced **0**, and drops the decimal truncation. That is a silent data change. **Flag the column** for a data-quality decision (default 0? NULL? reject?) instead of applying the guard by default |
| Numeric column compared to a string literal (`int_col = 'A1'`) | Both engines reject a non-numeric literal (TD 3535, RS plan-time). Where it *parses* on Teradata the literal was numeric-looking and TD coerced it | Do **not** rewrite as `int_col::varchar = 'A1'` to make it plan — that predicate is permanently false for numeric data. Flag: this is a data question about the source column and literal, not a syntax fix |
| `CASE` / `COALESCE` with mixed branch types (`THEN bigint … ELSE varchar`) | Teradata coerces implicitly (verified: plans on TD). Redshift: `CASE types character varying and bigint cannot be matched` | Cast branches to a common type — and **read the real target column types** from `svv_redshift_columns` / `information_schema.columns` to decide which side to cast, rather than guessing. On a 2,981-query partner corpus, supplying real column types resolved most `type_mismatch` and `ambiguous_reference` failures |

**Workflow:** apply the deterministic rules above to the well-understood bulk, then flag each
manual-rewrite construct with its suggested rewrite.

**Then prove it plans.** The confidence rubric below *estimates* correctness from rule weights and
never executes anything, so a statement can score 0.95 and still fail on the target. Once the target
DDL is deployed, run `EXPLAIN <converted statement>` on Redshift for every converted SELECT and view
(`EXPLAIN` cannot run a `CALL`; for a procedure, `CREATE OR REPLACE PROCEDURE` is only a parse
check: it does not resolve tables or columns, so a procedure that inserts into a missing table is
created and fails only at `CALL` (verified). `CALL` each procedure with test inputs against the
deployed schema). Classify each
failure by its **error text** (`common-errors.md` → *Error classification*), fix what is mechanical,
retry a bounded number of times (3–5), and flag the remainder. Two limits: `EXPLAIN` proves the
statement *plans*, not that it returns the same rows — row-level equivalence stays with
`validation-patterns.md`; and `relation`/`column does not exist` is a **schema gap, not a conversion
defect** — route it to the DDL backlog and keep it out of the conversion rate. Evidence for the
loop, as a partner reported it for a 2,981-query corpus (2,638 convertible; not reproduced here):
`EXPLAIN`-driven retry with the target's real column types rescued 546 statements that single-pass
rule application had left failing, and **208 of those 546 had failed on wrong table or column
references** — the class a rule table cannot see and execution catches on the first attempt. This is the same split the old converter used
(mechanical rules vs. flagged review items) — now applied directly by the AI.

## Complexity assessment

Score a file by summing a weight per matched construct, then map the total to a rating.
**Weights:** low = 1, medium = 3, high = 8.

**Pattern → complexity catalog** (what to scan for; extends the rule tables above):

| Complexity | Constructs |
|------------|-----------|
| **Low (1)** | SEL, ZEROIFNULL/NULLIFZERO, CHARACTERS, INDEX→STRPOS, FALLBACK/journal/CHECKSUM/MERGEBLOCKRATIO strip, BYTEINT, COMPRESS, bare TOP-N (→ `LIMIT`), MOD, CASCADE CONSTRAINTS, STRTOK, RENAME TABLE, CREATE INDEX removal, QUERY_BAND, bare LOGON, COLLECT STATISTICS, LOCKING FOR ACCESS, VOLATILE TABLE |
| **Medium (3)** | PRIMARY INDEX→DISTKEY, UNIQUE PI, PARTITION BY→SORTKEY, QUALIFY on a non-grouped column with GROUP BY (broken source), SAMPLE, CASESPECIFIC, FORMAT clause, MERGE INTO, HASHROW/HASHBUCKET, CLOB, INTERVAL type, JOIN INDEX→MV, QUANTILE, ADD_MONTHS, TD_UNPIVOT (native `UNPIVOT`), `TOP n PERCENT` / `TOP n WITH TIES` (window rewrite), BTEQ `.LOGON`/`.IMPORT`/`.EXPORT`/`.IF` |
| **High (8)** | PERIOD type, BLOB, UDT, stored procedures, macros, cursors, triggers, RESET WHEN, EXPAND ON, TD_NORMALIZE_OVERLAP, NONSEQUENCED, ALTER TABLE MODIFY, **temporal tables** (`AS VALIDTIME` / `AS TRANSACTIONTIME`, any temporal qualifier, temporal DML) |

| Score | Rating | Estimate |
|-------|--------|----------|
| < 50 | LOW | 1-2 weeks |
| 50-199 | MEDIUM | 2-6 weeks |
| 200-499 | HIGH | 6-12 weeks |
| 500+ | VERY HIGH | 3-6 months |

## Worked examples (golden input → output)

Concrete targets a correct conversion should match.

**DDL** (MULTISET + FALLBACK + PI + PPI + COMPRESS):

```sql
-- Teradata (FALLBACK is a table option: it goes after the name and a comma, before the column
-- list — `( … ) FALLBACK PRIMARY INDEX` is rejected with 3706, verified on 20.00.30.77)
CREATE MULTISET TABLE sales, FALLBACK (
    id INTEGER, store_id INTEGER, sale_dt DATE, amt DECIMAL(15,2) COMPRESS
)
PRIMARY INDEX (store_id)
PARTITION BY RANGE_N(sale_dt BETWEEN DATE '2020-01-01' AND DATE '2030-12-31' EACH INTERVAL '1' MONTH);
-- Redshift
CREATE TABLE sales (
    id INTEGER, store_id INTEGER, sale_dt DATE, amt DECIMAL(15,2) ENCODE az64
)
DISTKEY(store_id)
SORTKEY(sale_dt);
```

**SQL** (SEL + TOP + SUBSTR + ZEROIFNULL + keyword alias):

```sql
-- Teradata
SEL TOP 50 SUBSTR(name,1,3), ZEROIFNULL(amt) AS delta FROM t;
-- Redshift
SELECT SUBSTRING(name,1,3), COALESCE(amt, 0) AS "delta" FROM t
LIMIT 50;
```

**Stored procedure** (fragment):

```sql
-- Teradata:  REPLACE PROCEDURE p(OUT c INTEGER) ... SET c = ACTIVITY_COUNT;
-- Redshift:  CREATE OR REPLACE PROCEDURE p(OUT c INTEGER) LANGUAGE plpgsql AS $$
--              DECLARE n INTEGER; BEGIN ... GET DIAGNOSTICS n = ROW_COUNT; c := n; ... END; $$;
-- GET DIAGNOSTICS straight into an OUT or INOUT parameter leaves the parameter unchanged
-- (NULL for OUT, the passed value for INOUT); verified on Redshift Serverless after a 3-row
-- UPDATE. Read the count into a local variable, then assign the parameter.
```

**BTEQ → RSQL** (error handling):

```
-- Teradata:  .IF ERRORCODE <> 0 THEN .GOTO ERR  …  .QUIT 0  .LABEL ERR  .QUIT 1
-- RSQL:       \if :'ERRORCODE' <> '00000'   -- ERRORCODE is the SQLSTATE; :ERROR is a boolean
--               \goto ERR       -- RSQL has \goto / \label, forward jumps only
--             \endif
--             …
--             \exit 0
--             \label ERR
--             \echo 'error'
--             \exit 1
```

## Conversion confidence (deterministic rubric)

Score confidence per object from the **complexity of the rules applied** (not a free-form
guess), so it is reproducible across models and drives the HITL gate in `orchestration.md`:

| Highest-weight construct in the object | Confidence | Action |
|----------------------------------------|-----------|--------|
| Only **Low**-weight rules applied | ≥ 0.95 | auto-accept |
| Any **Medium**-weight construct | ≤ 0.85 | accept; note in report |
| Any **High**-weight / manual-rewrite construct | ≤ 0.70 | **auto-flag** → `manual_review.json` |
| Any **silent-divergence** construct (list below) | ≤ 0.80 | **auto-flag** → `manual_review.json` |
| Unconvertible kind (trigger, join index, UDT) | 0.0 | always flag |

**Precedence — the silent-divergence row wins.** Take the **lowest** confidence of every row that
matches, not the one the complexity tier suggests. A silent-divergence construct caps the object at
**≤ 0.80 and forces the flag regardless of its complexity tier**, and an unconvertible kind forces
0.0. Without this, the two rows collide and the wrong one wins: a plain `SET TABLE` (the keyword is
not in the complexity catalog, so it carries no weight) whose columns need only `COMPRESS` and
`FALLBACK` stripping has a *highest-weight* construct of Low, so row 1 would auto-accept it at
≥ 0.95 — silently shipping the exact divergence the row below exists to catch. The same object *with*
a `UNIQUE PRIMARY INDEX` lands on Medium (≤ 0.85, "accept; note in report") — better, but still an
accept, and still wrong: the report note is not a review gate. Low complexity is not low risk.

**Silent-divergence constructs** convert mechanically — the DDL compiles, nothing errors — but the
target then behaves differently, so the failure surfaces at reconciliation rather than at
conversion. They flag on *risk*, not on effort, so they **do not change the complexity weight**
(an object full of unique indexes is still mechanically simple to convert) — which is precisely why
they need the precedence rule above rather than a weight bump:

| Construct | What silently changes |
|-----------|----------------------|
| `SET TABLE` | Source rejected duplicate rows at insert; target keeps them. Flag regardless of any UNIQUE index — the guarantee is lost on the target, whatever the source data looked like |
| `UNIQUE PRIMARY INDEX`, USI, `UNIQUE` constraint | Source enforced uniqueness; target treats it as informational |
| `NONSEQUENCED VALIDTIME PRIMARY KEY` / `UNIQUE` | Source enforced uniqueness across all rows; target enforces nothing (see `temporal-tables.md`) |
| Bare `NUMBER` (no precision/scale) | Fractional values truncate if defaulted to `DECIMAL(38,0)` or to a bare `NUMERIC`/`DECIMAL` (Redshift reads those as `NUMERIC(18,0)`) — see `data-type-mapping.md` |
| `SELECT TOP n PERCENT`, `SELECT TOP n WITH TIES` | A `LIMIT n` port compiles and returns n rows; the source returned n % of the rows (rounded up) or every row tied at the cutoff (statement rows above). Flag so a reviewer checks the rewrite, and reconcile the row count |
| `ORDER BY` on a nullable key inside a window (`ROW_NUMBER()`, `RANK()`, the `RANK(col)` shorthand, running aggregates) or feeding a row cutoff (`TOP`, `LIMIT`, `QUALIFY`) | NULLs sort at opposite ends on the two engines, so a port without an explicit `NULLS FIRST`/`NULLS LAST` keeps different rows or computes different ranks. Score the **source**: a key not declared `NOT NULL` counts as nullable, and the flag stands even when the converted output carries the clause (same input → same score). A final presentation `ORDER BY` with no cutoff changes only the order rows arrive in — add the clause, do not flag |
| `STRTOK(s, delims, n)` | The obvious port `SPLIT_PART(s, delims, n)` compiles and returns a token, but it counts empty fields and splits on the whole delimiter string, so it returns a different token or `''`. Flag so a reviewer confirms the `REGEXP_SUBSTR` rewrite and the delimiter class |
| `MAVG` / `AVG` over an integer column | Teradata returns `FLOAT`; Redshift `AVG` over an integer truncates to an integer. An uncast port compiles and returns whole numbers. Cast to `DOUBLE PRECISION` |
| `QUANTILE(n, col)` | The obvious port `NTILE(n) - 1` compiles and returns n buckets, but it splits tied values across buckets; Teradata keeps them together. Flag so a reviewer confirms the rank-based rewrite and its direction (explicit `ASC` is reversed) |

Weights are the Low/Medium/High tiers in the complexity catalog above. Same input → same
confidence regardless of model.

## `manual_review.json` (contract)

Produced by conversion, consumed by `reporting.md`. One entry per flagged object:

```json
{
  "items": [
    {
      "object": "BANKING_DW.proc_x",
      "object_kind": "procedure|table|view|macro|bteq|sql",
      "construct": "multi-result macro",
      "location": "file/line or statement index",
      "snippet": "…offending source…",
      "suggested_rewrite": "…from the manual-rewrite table above…",
      "confidence": 0.7,
      "status": "open|accepted|rewritten"
    }
  ],
  "summary": { "objects": 0, "needs_review": 0, "min_confidence": 1.0 }
}
```

The `summary` shape matches what the `orchestration.md` HITL gate reports.

## Golden corpus (acceptance scoring key)

Input→output pairs the conversion must reproduce, each tagged with the rule it exercises. Use as
the yardstick when comparing conversions across models: a converted object is "correct" when it
matches the intent below **and** runs on Redshift.

### Critical-10 (one per critical rule)

| # rule | Teradata | Redshift |
|--------|----------|----------|
| 1 SUBSTR | `SELECT SUBSTR(name,1,5) FROM t;` | `SELECT SUBSTRING(name,1,5) FROM t;` |
| 2 keyword alias | `SELECT SUM(amt) AS delta FROM t;` | `SELECT SUM(amt) AS "delta" FROM t;` |
| 3 ROLLUP alias | `SELECT region r, SUM(amt) FROM t GROUP BY ROLLUP(r);` | `SELECT region r, SUM(amt) FROM t GROUP BY ROLLUP(region);` |
| 4 MERGE alias | `MERGE INTO tgt t USING src s ON t.id=s.id …` | `MERGE INTO tgt USING src s ON tgt.id=s.id …` (no target alias; qualify with table name) |
| 5 NULL(TYPE) | `SELECT NULL (DATE) FROM t;` | `SELECT NULL::DATE FROM t;` |
| 6 MOD | `SELECT id MOD 10 FROM t;` | `SELECT id % 10 FROM t;` |
| 7 CASCADE | `DROP TABLE t CASCADE CONSTRAINTS;` | `DROP TABLE t CASCADE;` |
| 8 STRTOK | `SELECT STRTOK(name,',',2) FROM t;` | `SELECT NULLIF(REGEXP_SUBSTR(name, '[^,]+', 1, 2), '') FROM t;` |
| 9 UPDATE alias | `UPDATE a FROM t1 AS a, s SET c='x' WHERE a.id=s.id;` | `UPDATE t1 SET c='x' FROM s WHERE t1.id=s.id;` |
| 10 QUANTILE | `SELECT QUANTILE(4,salary) FROM emp;` | `SELECT (RANK() OVER (ORDER BY salary ASC NULLS FIRST) - 1) * 4 / COUNT(*) OVER () FROM emp;` |

### Manual-rewrite constructs

**QUALIFY — native in Redshift; keep as-is, including with `GROUP BY`:**

```sql
-- TD plain QUALIFY → RS keeps it (native). Redshift restriction: when QUALIFY directly
-- follows FROM, the FROM relation must have an alias — add one if the TD source lacks it.
SELECT id, k, d FROM t src QUALIFY ROW_NUMBER() OVER (PARTITION BY k ORDER BY d DESC) = 1;

-- TD QUALIFY with GROUP BY: both engines apply QUALIFY after grouping, so the window can use
-- grouping columns and aggregates only. Converts unchanged (same rows on both, verified):
SELECT k, COUNT(*) AS n FROM t GROUP BY k
  QUALIFY RANK() OVER (ORDER BY COUNT(*) DESC) <= 3;

-- Dedupe-then-aggregate: TD writes the QUALIFY in a derived table. Keep the shape; Redshift
-- needs the alias inside it (`t src`), and the nullable ts key needs NULLS LAST to keep
-- Teradata's row (TD sorts NULL last on DESC, RS first). This is also the rewrite for a stored
-- view or macro that puts the same QUALIFY straight into the grouped query — TD stores that but
-- fails every execution with 3504, so flag it as a source defect (manual-rewrite table above).
-- TD:
SELECT k, SUM(amt) AS s
FROM (SELECT k, amt FROM t QUALIFY ROW_NUMBER() OVER (PARTITION BY k ORDER BY ts DESC) = 1) d
GROUP BY k;
-- RS:
SELECT k, SUM(amt) AS s
FROM (SELECT k, amt FROM t src QUALIFY ROW_NUMBER() OVER (PARTITION BY k ORDER BY ts DESC NULLS LAST) = 1) d
GROUP BY k;
```

**PERIOD type → two columns:**

```sql
-- TD
CREATE TABLE emp (id INT, employment PERIOD(DATE));
-- RS
CREATE TABLE emp (id INT, employment_start DATE, employment_end DATE);
```

**RESET WHEN → windowed grouping (running total restarts when flag=1):**

```sql
-- TD
SELECT id, amt,
       SUM(amt) OVER (ORDER BY id RESET WHEN flag = 1 ROWS UNBOUNDED PRECEDING) AS running
FROM t;
-- RS: build a group id that increments on each reset, then sum within the group
WITH g AS (
  SELECT id, amt,
         SUM(CASE WHEN flag = 1 THEN 1 ELSE 0 END) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING) AS grp
  FROM t
)
SELECT id, amt,
       SUM(amt) OVER (PARTITION BY grp ORDER BY id ROWS UNBOUNDED PRECEDING) AS running
FROM g;
```

**TD_UNPIVOT → native UNPIVOT** (both drop NULL values by default; verified):

```sql
-- TD
SELECT * FROM TD_UNPIVOT(
  ON (SELECT id, q1, q2, q3, q4 FROM sales) USING VALUE_COLUMNS('v') UNPIVOT_COLUMN('quarter')
  COLUMN_LIST('q1','q2','q3','q4')
) AS x;
-- RS
SELECT * FROM (SELECT id, q1, q2, q3, q4 FROM sales)
UNPIVOT (v FOR quarter IN (q1, q2, q3, q4));
-- TD INCLUDE_NULLS('Yes') → RS UNPIVOT INCLUDE NULLS (v FOR quarter IN (…))
```

> EXPAND ON, TD_NORMALIZE_OVERLAP, NONSEQUENCED, ALTER TABLE MODIFY, cursors, triggers, join
> indexes → apply the manual-rewrite table above and record each in `manual_review.json`.

### Full DDL (MULTISET + multi-col PI + PPI + COMPRESS + FALLBACK)

```sql
-- TD
CREATE MULTISET TABLE sales, FALLBACK (
    a INTEGER, b INTEGER, dt DATE, amt DECIMAL(15,2) COMPRESS
)
PRIMARY INDEX (a, b)
PARTITION BY RANGE_N(dt BETWEEN DATE '2020-01-01' AND DATE '2030-12-31' EACH INTERVAL '1' MONTH);
-- RS  (multi-col PI → DISTSTYLE EVEN; PPI → SORTKEY; COMPRESS → ENCODE; FALLBACK dropped)
CREATE TABLE sales (
    a INTEGER, b INTEGER, dt DATE, amt DECIMAL(15,2) ENCODE az64
)
DISTSTYLE EVEN
SORTKEY(dt);
```

### Macro (type-2, returns rows)
A macro ending in a `SELECT` becomes a procedure returning a **refcursor** (not `RAISE INFO`) —
see `stored-procedure-migration.md` → *Multi-statement macro pattern (type 2)*.

### BTEQ → RSQL block

```
-- TD (BTEQ)
.IMPORT VARTEXT '|' FILE=data.txt
.REPEAT *
USING (col1 VARCHAR(50), col2 INTEGER)
INSERT INTO staging VALUES (:col1, :col2);
.IF ERRORCODE <> 0 THEN .GOTO ERR
BT;
INSERT INTO target SELECT * FROM staging;
.IF ERRORCODE <> 0 THEN .GOTO ERR
ET;
.IF ERRORCODE <> 0 THEN .GOTO ERR
.QUIT 0
.LABEL ERR
.QUIT 1
-- RS (RSQL)
COPY staging FROM 's3://bucket/data.txt' IAM_ROLE 'arn:aws:iam::acct:role/role' DELIMITER '|';
\if :'ERRORCODE' <> '00000'
  \echo 'load failed'
  \exit 1          -- ERR only exits here; if the ERR block does more, \goto ERR and \label ERR
\endif
BEGIN;
INSERT INTO target SELECT * FROM staging;
\if :'ERRORCODE' <> '00000'
  \echo 'insert failed'
  \exit 1          -- leaving the session rolls the open transaction back
\endif
COMMIT;
\if :'ERRORCODE' <> '00000'
  \echo 'commit failed'
  \exit 1
\endif
\exit 0
```

Run as written (table names aside) on RSQL 1.1.2 against Redshift Serverless, through the wrapper in
`bteq-to-rsql.md` → *Shell wrapper pattern*: with the file in S3 the script loads 3 rows into
`target` and exits 0; with the key missing, COPY fails (`The specified S3 prefix … does not exist`),
the first branch prints `load failed`, and rsql exits 1. Each check follows the statement it guards,
as each `.IF ERRORCODE` does. Two placements look equivalent and are not: a check before the load
tests whatever ran before it, and a check after `COMMIT` alone misses a failed `INSERT`, because that
`COMMIT` reports `'00000'` (verified; see *Transaction control* in `bteq-to-rsql.md`).
