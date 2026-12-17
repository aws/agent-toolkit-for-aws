# Temporal tables (VALIDTIME / TRANSACTIONTIME) → Redshift

> **Evidence basis:** the Redshift side is **live-verified**; the Teradata side is
> documentation-grounded. Verified on the eval Redshift cluster with real fixtures:
>
> | Claim | Result |
> |---|---|
> | Implicit-`CURRENT VALIDTIME` rewrite returns only current rows | 2 of 3 rows ✓ |
> | No predicate (`NONSEQUENCED`) returns all history | 3 of 3 ✓ |
> | `AS OF <past date>` returns the historical version | returned `Reno`, not `Seattle` ✓ |
> | **`NULL` open-end silently drops every open row on `AS OF`** | **0 rows returned** ✓ |
> | The `COALESCE` bridge recovers it | 1 row ✓ |
> | Closing a `TIMESTAMP` `valid_to` with a `DATE` reads as still-open until next day | open at `DATE '2026-03-01'`, closed at `TIMESTAMP '2026-03-01 09:00'` ✓ |
> | `UPDATE` splits the row rather than overwriting | 1 row → 2 rows, 1 current, history preserved ✓ |
> | Logical `DELETE` closes the period and keeps the row | 2 rows remain, 0 current ✓ |
>
> Verified on Teradata 20.00.30.77: the **`PERIOD` type works** — literals, `BEGIN()`/`END()`, and
> `PERIOD` columns in tables all behave as described. What both shared TD hosts reject is the
> **temporal layer**: `AS VALIDTIME`, `AS TRANSACTIONTIME` and every qualifier return
> `Error 3706: Temporal operations are not supported on this system`.
>
> **The cause of that disable is not established.** 3706 is Teradata's *syntax*-error class, and this
> build's own `DBC.QryLogFeatureListV` names feature 34 "Teradata Temporal" — so the database knows
> the feature. It may be a DBS Control setting rather than a licence; ask the cluster administrator,
> and do not repeat a licensing claim that has not been checked.
>
> **What remains unverified is therefore narrow:** that Teradata's qualifiers carry the *source*
> semantics described below (what `CURRENT VALIDTIME` implies, how `SEQUENCED` differs, how temporal
> `UPDATE` splits). Those come from the docs. The Redshift SQL this file tells you to emit has been
> run. Sources: Teradata Vantage *Temporal Table Support* (B035-1182), white paper *Enabling the
> Temporal Data Warehouse* (EB-6425).

Redshift does not document a temporal-table feature — no valid-time or transaction-time tables, no
`AS OF` query. Confirm that in the current
[Amazon Redshift SQL reference](https://docs.aws.amazon.com/redshift/latest/dg/c_SQL_commands.html)
before relying on it; if native temporal support appears, revisit this file. Until then every
construct here converts to explicit columns plus explicit predicates, so
this whole topic is a **manual rewrite**: score it **High (8)** and always flag it.

## Why this is dangerous rather than merely unsupported

Teradata implements temporal by **query rewrite** — it silently appends period predicates. A bare

```sql
SELECT * FROM customer_dim;          -- on a valid-time table
```

is rewritten by Teradata to something equivalent to

```sql
SELECT * FROM customer_dim
WHERE BEGIN(valid_period) <= CURRENT_DATE AND END(valid_period) > CURRENT_DATE;
```

**The query text contains no temporal syntax.** Convert it verbatim and Redshift returns *every
historical version of every row* instead of the current ones — no error, a much larger result set,
and any aggregate over it is wrong. This is the single most important thing to catch: the risk is
in queries that look completely ordinary. A **transaction-time** table is scoped the same way on its
own timeline, to the rows not yet superseded, and a bi-temporal table on both (*The implicit
default*, under Query qualifiers).

**Detection:** you cannot find these by scanning SQL. Identify temporal *tables* during discovery
(`DBC.TablesV.TemporalProperty`, and `PERIOD` columns carrying `AS VALIDTIME` /
`AS TRANSACTIONTIME` in `SHOW TABLE`), then treat **every query touching them** as affected.

## Table shapes

| Teradata | Meaning | Redshift target |
|---|---|---|
| `PERIOD(DATE)` or `PERIOD(TIMESTAMP…)` `NOT NULL AS VALIDTIME` | when the fact is true in the real world | SCD Type 2: `valid_from`, `valid_to`, `is_current` |
| `PERIOD(TIMESTAMP(6) WITH TIME ZONE) NOT NULL AS TRANSACTIONTIME` | when the row was known to the database; **system-maintained and append-only** | audit/history table with `row_inserted_at`, `row_superseded_at`; never updated in place. **Convention: `TIMESTAMPTZ` columns (the source period is `WITH TIME ZONE`), and the open row carries the sentinel `'9999-12-31 23:59:59+00'` in `row_superseded_at`, never `NULL`** — see below |
| both columns (bi-temporal) | double historization | both column sets — and every query must state which timeline it means |

`VALIDTIME` may be a date or timestamp period; `TRANSACTIONTIME` **must** be a timestamp period.

**Why a sentinel and not `NULL` for the open row.** Teradata's `TRANSACTIONTIME` period is
half-open `[begin, end)` with `UNTIL_CHANGED` as the open end, and every temporal predicate is a
range test on that end. A far-future sentinel keeps the Redshift columns half-open too, so
*every* qualifier below becomes one uniform `row_inserted_at <= t AND row_superseded_at > t`,
`AS OF` included. `NULL` breaks that: `NULL > t` is never true, so an `AS OF` query silently drops
every currently-open row and there is no error to catch it. Apply the same convention to
`valid_to` for the `VALIDTIME` columns so the two timelines rewrite identically.

**Match the sentinel's grain to the column's type.** `VALIDTIME` may be a date or a timestamp
period (above), and its predicates compare against `CURRENT_DATE` / `DATE '<d>'` while
transaction-time compares against `CURRENT_TIMESTAMP` / a timestamp literal. Storing a timestamp
literal in a `DATE` column truncates the time part, and mixing grains across a comparison invites
off-by-one bugs at the boundary:

| Column | Type | Open-row sentinel |
|---|---|---|
| `valid_to` from `PERIOD(DATE)` | `DATE` | `'9999-12-31'` |
| `valid_to` from `PERIOD(TIMESTAMP…)` | `TIMESTAMP` | `'9999-12-31 23:59:59'` |
| `valid_to` from `PERIOD(TIMESTAMP… WITH TIME ZONE)` | `TIMESTAMPTZ` | `'9999-12-31 23:59:59+00'` |
| `row_superseded_at` from `AS TRANSACTIONTIME` | **`TIMESTAMPTZ`** — the source period is `WITH TIME ZONE` | `'9999-12-31 23:59:59+00'` |

**Keep both sides of every comparison the same type.** Teradata's `TRANSACTIONTIME` period is
`WITH TIME ZONE`, so map it to `TIMESTAMPTZ`, not plain `TIMESTAMP` — the source column *is*
zone-aware and dropping that loses information the source carried. In Redshift
`CURRENT_TIMESTAMP` is **`timestamp with time zone`** while `GETDATE()` and a bare `TIMESTAMP '<t>'`
literal are **without** (verified on the eval cluster: `CURRENT_TIMESTAMP` renders
`2026-09-22 16:26:03-07`, `GETDATE()` renders `2026-09-22 16:26:04`). So with a `TIMESTAMPTZ`
column, compare against `CURRENT_TIMESTAMP` and `TIMESTAMPTZ '<t>'`; with a plain `TIMESTAMP`
column, compare against `GETDATE()` and `TIMESTAMP '<t>'`. This is a **type-fidelity** rule: it keeps
the comparison free of an implicit cast and keeps the converted SQL readable and portable.

> **Tested, and the scarier version of this rule did not reproduce.** An earlier draft here claimed
> that comparing a plain `TIMESTAMP` column against `CURRENT_TIMESTAMP` shifts the row's open/close
> boundary by the session UTC offset. Probed on Redshift in an `America/Los_Angeles` session with
> boundary values at ±3 hours: **both forms agreed** (`GETDATE()` and `CURRENT_TIMESTAMP` returned the
> same open/closed verdict). Redshift resolved the mixed-type comparison in the session zone on both
> sides, so wall-clock ordering was preserved. Follow the type-matching rule above for fidelity and
> clarity, but do **not** tell a customer their boundaries will move — that specific divergence is
> unproven, and the claim was removed rather than left standing on reasoning alone.

If an existing target schema already uses `NULL`, translate with
`COALESCE(row_superseded_at, '9999-12-31 23:59:59+00')` — or the date-grained equivalent — in every
predicate rather than mixing conventions.

## Query qualifiers

Each qualifier prefixes the statement. Translate by writing the predicate Teradata would have
generated.

**`{now}` and `{t}` below stand for the literal that matches the period column's declared type** — the
same rule as the sentinel table above, and it keys on **type**, not just grain, because Redshift's
"now" functions differ in time-zone awareness:

| Column type | `{now}` | `{t}` |
|---|---|---|
| `DATE` (from `PERIOD(DATE)`) | `CURRENT_DATE` | `DATE '<d>'` |
| `TIMESTAMP` (from `PERIOD(TIMESTAMP…)`, no time zone) | **`GETDATE()`** | `TIMESTAMP '<t>'` |
| `TIMESTAMPTZ` (from `PERIOD(… WITH TIME ZONE)`, incl. all `TRANSACTIONTIME`) | `CURRENT_TIMESTAMP` | `TIMESTAMPTZ '<t>'` |

Two distinct mismatches to avoid, both silent:

- **Grain.** Substituting a `DATE` literal against a `TIMESTAMP` column bites at the boundary: a row
  closed at `'2026-03-01 09:00'` is still open at `DATE '2026-03-01'` (midnight) but closed at
  `TIMESTAMP '2026-03-01 09:00'`.
- **Time-zone awareness.** `CURRENT_TIMESTAMP` is `timestamp with time zone`; `GETDATE()` and a bare
  `TIMESTAMP '<t>'` literal are without. Match the literal to the column's type so the comparison
  carries no implicit cast — which is why the timestamp row above says `GETDATE()`. A boundary shift
  from mixing them was **tested and did not reproduce** (see the note under the sentinel table), so
  treat this as fidelity and readability, not as a known data-divergence risk.

| Teradata qualifier | Redshift rewrite |
|---|---|
| *(none — the implicit default)* on a **valid-time** table | `WHERE valid_from <= {now} AND valid_to > {now}` (*Temporal Behavior* 0; on an `ANSIQUALIFIER` system see *The implicit default*, below) |
| *(none)* on a **transaction-time** table | `WHERE row_superseded_at > CURRENT_TIMESTAMP`, the same predicate as `CURRENT TRANSACTIONTIME` |
| *(none)* on a **bi-temporal** table | both: `WHERE valid_from <= {now} AND valid_to > {now} AND row_superseded_at > CURRENT_TIMESTAMP` |
| `CURRENT VALIDTIME` | same as the valid-time default; make it explicit |
| `SEQUENCED VALIDTIME` | keep the period columns in the result and group/join on overlap; per-row validity is meaningful |
| `NONSEQUENCED VALIDTIME` | no period predicate — treat the period columns as ordinary data (this is the "all history" form) |
| `VALIDTIME AS OF DATE '<d>'` | `WHERE valid_from <= {t} AND valid_to > {t}` |
| `CURRENT TRANSACTIONTIME` | `WHERE row_superseded_at > CURRENT_TIMESTAMP` — the open row carries the sentinel, so this is the same range test as `AS OF`, evaluated at now. Do **not** write `IS NULL`: under the sentinel convention it matches nothing |
| `TRANSACTIONTIME AS OF TIMESTAMP '<t>'` | `WHERE row_inserted_at <= TIMESTAMPTZ '<t>' AND row_superseded_at > TIMESTAMPTZ '<t>'` — `TIMESTAMPTZ` to match the column type, per the grain table above |
| `NONSEQUENCED VALIDTIME AND NONSEQUENCED TRANSACTIONTIME` | no predicates on either timeline — full bi-temporal history |
| `NONTEMPORAL` | no predicates; also **flag it** — the source author deliberately bypassed temporal semantics, so the intent needs confirming |

**The implicit default.** The Teradata docs give two settings of the DBS Control field *Temporal
Behavior*. With **0**, a statement with no qualifier runs as `CURRENT VALIDTIME AND CURRENT
TRANSACTIONTIME`: it sees only the open rows on **every timeline the table has**. A transaction-time
table therefore needs its `row_superseded_at` predicate as much as a valid-time table needs its
validity one; port only the valid-time side and a transaction-time query returns every superseded
version of each row. With **1**, the session qualifier is `ANSIQUALIFIER`, which the docs describe
as the mode that ANSI-compatible temporal tables require; this file does not say what a
qualifier-less query returns in that mode. Discovery records the value
(`collection_meta.temporal_qualifier`, from `HELP SESSION`; see `discovery-queries.md`). When it is
`ANSIQUALIFIER`, or was not collected, still write the predicates in the rows above, and **flag**
every query that relies on the implicit default so the source team confirms on Teradata which rows
it returns.
Evidence: docs only. The shared test system reports `ANSIQUALIFIER` but rejects every temporal
statement (3706), so none of this was run.

## DML — the part that has no mechanical equivalent

Teradata maintains history **automatically**: an `INSERT`, `UPDATE` or `DELETE` on a temporal table
creates the history row for you. Redshift does none of this, so the *application* becomes
responsible for it.

| Teradata | What it does | Redshift |
|---|---|---|
| `UPDATE` on a valid-time row | **splits the row**: closes the current period and inserts a new row for the new value — one statement, two or three resulting rows | explicit two-step `MERGE`: close the open row (`valid_to = {now}`, `is_current = FALSE`), then insert the new version |
| `DELETE` on a valid-time row | **logical**: closes the validity period, the row remains | `UPDATE … SET valid_to = {now}, is_current = FALSE` — not a `DELETE` |
| any valid-time close (`{now}` above) | — | `{now}` is the **type-matched** literal from the Query-qualifiers table: `CURRENT_DATE` for a `DATE` column, `GETDATE()` for a plain `TIMESTAMP` column, `CURRENT_TIMESTAMP` for a `TIMESTAMPTZ` one. Closing a `TIMESTAMP` `valid_to` with a `DATE` sets it to midnight, so a row closed mid-day reads as still open until the next day; and use the literal that matches the column's type, per the type-fidelity rule above |
| `DELETE` on a transaction-time row | closes the transaction period; transaction-time tables are **append-only** and rows are never physically removed | never `DELETE`; set `row_superseded_at` |
| any DML on `TRANSACTIONTIME` | the column is system-maintained; it cannot be set by the application | the application must now write the timestamps itself |

A converted `UPDATE` that is *not* rewritten as close-then-insert silently destroys history: it
overwrites the current row, the row count stays the same, and the prior version is simply gone.

## Constraints

`NONSEQUENCED VALIDTIME PRIMARY KEY` / `UNIQUE` treat the valid-time column as ordinary data —
uniqueness across all rows, not per point in time. Redshift enforces neither, so this joins the
**silent-divergence** list in `conversion-rules.md`: declare the constraint for the optimizer and
enforce it in the load.

## Conversion checklist

1. Flag every temporal table in `manual_review.json` with confidence ≤ 0.70 — this is a design
   decision, not a mapping.
2. Emit the SCD Type 2 column set and state the naming used, so downstream queries can be rewritten
   consistently.
3. Rewrite **every** query against the table, including those with no temporal syntax, adding the
   predicate the default qualifier implied on **each** timeline the table has (valid-time,
   transaction-time, or both), and flag them when the source's temporal qualifier is
   `ANSIQUALIFIER` or unknown.
4. Convert temporal DML to explicit `MERGE` logic and have a human confirm the history semantics.
5. Do not attempt to migrate transaction-time history mechanically — decide with the customer
   whether it is reloaded, archived to S3, or dropped. **If it is archived to S3, treat it as
   sensitive history and apply the staging-bucket rules from `data-migration-patterns.md`**:
   default encryption at rest (SSE-KMS preferred over SSE-S3, so access is auditable and revocable
   per key), a bucket policy denying non-TLS access (`"aws:SecureTransport": "false"` → `Deny`), and
   S3 access logging or CloudTrail S3 data events. Transaction-time history is the record of *who
   knew what, when* — it is usually the most audit-sensitive data in the warehouse, and archiving it
   moves it out of the database's access controls into the bucket's, so the bucket has to carry
   equivalent protection. Prefer a dedicated prefix or bucket with its own KMS key over reusing the
   migration staging bucket, whose lifecycle rules are likely set for throwaway extracts.
