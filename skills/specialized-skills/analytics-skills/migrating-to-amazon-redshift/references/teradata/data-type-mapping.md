# Teradata → Redshift Data Type Mapping

## Complete type map

| Teradata Type | Redshift Type | Notes |
|---------------|---------------|-------|
| BYTEINT | SMALLINT | Smallest integer type in RS |
| SMALLINT | SMALLINT | Direct mapping |
| INTEGER | INTEGER | Direct mapping |
| BIGINT | BIGINT | Direct mapping |
| FLOAT | DOUBLE PRECISION | Floating point |
| DECIMAL(p,s) | DECIMAL(p,s) | Preserve precision and scale |
| NUMBER | `DECIMAL(p,s)` with explicit precision and scale; **never** a bare `NUMERIC` or `DECIMAL` | Bare `NUMBER` is flexible-scale (**holds fractions**). Do **not** default it to `DECIMAL(38,0)` (drops every fraction), and do not write a bare `NUMERIC`/`DECIMAL` either: Redshift reads those as `NUMERIC(18,0)` (verified live: `1.25` is stored as `1`). Choose from discovery stats: integer-only observed → `DECIMAL(38,0)`; fractional observed → `DECIMAL(38,18)` or `DOUBLE PRECISION`; stats unavailable → `DECIMAL(38,18)` provisionally. **Flag every bare `NUMBER` column for review, whichever branch applies** (silent-divergence list in `conversion-rules.md`): stats describe today's rows, and a later load can carry fractions that `DECIMAL(38,0)` truncates with no error. Only a reviewer who knows the column is integer by contract can clear the integer branch. `DECIMAL(38,18)` keeps 18 fractional and 20 integer digits (verified): a larger integer fails the load with `Numeric data overflow`, but fractional digits past the 18th round silently, and Teradata's bare `NUMBER` can hold more of them |
| NUMERIC(p,s) | NUMERIC(p,s) | Preserve precision and scale |
| CHAR(n) | `CHAR(n)` **only if the data is ASCII-only and `n <= 4096`**: a `CHARACTER SET LATIN` column whose profile (*Multibyte sizing* below) finds no non-ASCII value. Every other case is `VARCHAR`: `VARCHAR(n)` if ASCII-only and `n > 4096`; **`VARCHAR(min(3n, 65535))` if `LATIN` and the profile found non-ASCII values, or the column was not profiled**; **`VARCHAR(min(4n, 65535))` if `CHARACTER SET UNICODE`/`GRAPHIC`**; **`VARCHAR(min(4n, 65535))` if the charset is unknown** (flag to verify). These are the same rules as the sizing table below | Two independent limits, and only one of them is about encoding. **Width:** Redshift `CHAR` caps at **4096** — verified live, `CHAR(4096)` creates and `CHAR(4097)` fails with `length for type bpchar cannot exceed 4096`; Teradata `CHAR` goes far wider (`CHAR(32000)` is accepted on 20.00.30.77, `CHAR(64000)` fails with TD 3798). An ASCII-only source column wider than 4096 therefore has no `CHAR` target at all and must become `VARCHAR` — this one fails at `CREATE TABLE`, not at COPY. **Encoding:** Redshift `CHAR` accepts **ASCII only** — verified, `'niño'` into a `CHAR` column fails with `CHAR string contains invalid ASCII character: c3 b1`. `LATIN` is single-byte on Teradata but it is **not ASCII**: it holds `é`, `ñ`, `€` and the other characters above 0x7F (verified, `'café'` is stored as hex `636166E9`), so a `LATIN` column is `CHAR`-safe only when its data is. A non-ASCII source `CHAR` converts to `VARCHAR`, sized by the rule below and clamped at `VARCHAR`'s own ceiling of 65535 (verified: 65536 fails). Never let an **unknown** charset or an unprofiled `LATIN` column fall through to `CHAR(n)`: the DDL converts cleanly and the non-ASCII rows are then rejected at COPY |
| VARCHAR(n) | VARCHAR(adjusted_n) | **See multibyte sizing below** |
| CLOB | `VARCHAR(65535)` if ≤ 64 KB, else **flag → S3 offload** | RS stored VARCHAR max = **65,535 bytes** (not 16 MB — that limit is SUPER/in-memory). TD CLOB holds up to 2 GB; offload large CLOBs to S3 and keep a VARCHAR reference column (same as BLOB). |
| BLOB | `VARBYTE(n)` sized from the largest source value (`MAX(BYTES(col))`) when the whole row fits a COPY input row, else **flag → S3 offload** and keep a `VARCHAR` S3-key reference column | TD `BLOB` defaults to a 2,097,088,000-byte maximum (verified on 20.00.30.77), far past anything Redshift loads in one row. Take the `VARBYTE` width limit from the [VARBYTE](https://docs.aws.amazon.com/redshift/latest/dg/r_VARBYTE_type.html) reference and the per-row size limit from [COPY](https://docs.aws.amazon.com/redshift/latest/dg/r_COPY.html). The COPY row limit is the tighter one, so a column that fits `VARBYTE(n)` in DDL can still fail at load. A bare `VARBYTE` is `VARBYTE(64000)`. |
| BYTE(n) / VARBYTE(n) | VARBYTE(n) | Binary data |
| DATE | DATE | Direct mapping |
| TIME | TIME | Direct mapping |
| TIMESTAMP | TIMESTAMP | Direct mapping |
| TIMESTAMP WITH TIME ZONE | TIMESTAMPTZ | Timezone-aware |
| INTERVAL YEAR, MONTH, YEAR TO MONTH | `INTERVAL YEAR TO MONTH` | Redshift has interval column types; confirm the supported qualifiers in the current [interval data types](https://docs.aws.amazon.com/redshift/latest/dg/r_interval_data_types.html) reference before relying on this row. On Redshift Serverless, every Teradata qualifier was accepted and stored as one of two types (verified), and `date + interval_col` works. Not verified: whether your extract path carries intervals into a Parquet COPY; if it doesn't, stage as `VARCHAR` and cast |
| INTERVAL DAY, HOUR, MINUTE, SECOND and their ranges (`DAY TO SECOND`, `HOUR TO MINUTE`, …) | `INTERVAL DAY TO SECOND` | Fractional seconds keep up to 6 digits on both engines. Same load caveat as the row above |
| JSON | SUPER | RS native semi-structured type |
| XML | `VARCHAR(65535)` if ≤ 64 KB, else **flag → S3 offload** | No native XML type in RS. TD `XML` defaults to the same 2,097,088,000-byte maximum as `CLOB` (verified on 20.00.30.77), so it needs the same size check and offload. (`VARCHAR(MAX)` is also valid Redshift and means the same 65,535 bytes; the explicit width matches the CLOB row.) |
| PERIOD(DATE) | Two DATE columns | Split into start_date, end_date |
| PERIOD(TIMESTAMP) | Two TIMESTAMP columns | Split into start_ts, end_ts |

**LOBs offloaded to S3** (the CLOB, BLOB and XML rows) leave the warehouse's access controls for the bucket's. Put the offload prefix under the S3 security rules in `data-migration-patterns.md` §3: default encryption at rest (SSE-KMS preferred), a bucket policy that denies non-TLS access, and access logging. Treat it like a staging prefix, not as a lesser copy.

## Multibyte sizing (VARCHAR and CHAR)

Teradata `VARCHAR(n)` measures **characters**; Redshift `VARCHAR(n)` measures **bytes** of UTF-8,
where one character takes 1 to 4 bytes. So size by the column's **character set and data**, never by
a length tier (a length-only cap rejects multibyte rows on COPY). Always clamp to the 65,535-byte
max. The widths used on this page (`VARCHAR` 65,535 bytes, `CHAR` 4,096 bytes) come from the
[character types](https://docs.aws.amazon.com/redshift/latest/dg/r_Character_types.html)
reference; check it there if Redshift rejects a width these rules produce.

| Source column | Redshift size |
|---------------|---------------|
| `CHARACTER SET UNICODE` / `GRAPHIC` | `min(4 * n, 65535)` |
| `CHARACTER SET LATIN`, profiled, **no** non-ASCII value | `n` (as-is) — and note in the report that the width fits today's rows only |
| `CHARACTER SET LATIN`, non-ASCII values found, **or not profiled** | `min(3 * n, 65535)` |
| Unknown (DDL text with no `CHARACTER SET` clause and no catalog access) | `min(4 * n, 65535)` + note to verify |

**`LATIN` is not ASCII, so `n` is not its UTF-8 width.** Teradata stores each `LATIN` character in
one byte, but the characters above 0x7F take more in UTF-8: verified on 20.00.30.77 in a UTF-8
session, `'café'` measures 5 bytes, `'ñäöü'` 8 and `'a€b'` 5. Every `LATIN` character is at most 3
bytes in UTF-8, hence `3 * n`. An undersized column fails loudly or silently depending on the path
(both verified): inserting `'café'` into `VARCHAR(4)` fails with `value too long for type character
varying(4)`, but `CAST('café' AS VARCHAR(4))` returns `'caf'` with no error, so an `INSERT … SELECT`
that casts to the target width loses data silently.

**Profile `LATIN` columns before choosing `n`.** `discovery-queries.md` → *Character-set profile*
gives the query: per column, the count of rows with a non-ASCII character and the widest value's
UTF-8 byte count. No non-ASCII row → `n` (and `CHAR(n)` stays possible); any non-ASCII row, or no
profile → `min(3 * n, 65535)`. The profile describes today's rows, as the `NUMBER` profile does: an
ASCII-only column sized `n` fails the first later load that carries an accented name, so say so in
the report. The measured byte count is a check, not the width: it can never exceed `3 * n`.

**Take `n` from the declared length.** `DBC.ColumnsV.ColumnLength` is in bytes of the server
character set, so a `UNICODE` column reports twice its declared length (verified: `VARCHAR(10)
CHARACTER SET UNICODE` → 20, `LATIN` → 10). Use `SHOW TABLE`, or `ColumnLength / 2` for `UNICODE`.

If the computed width (`4 * n` or `3 * n`) would exceed 65,535, clamp to `VARCHAR(65535)` and
**flag** if the source can actually exceed that byte length (candidate for S3 offload, like CLOB).
A `LATIN VARCHAR(30000)` with non-ASCII values is one: `3 * n` is 90,000.

The same sizing applies to **`CHAR(n)`**, with one extra constraint: Redshift `CHAR` is
ASCII-only, so a source `CHAR` with any non-ASCII value must become `VARCHAR`, not a wider `CHAR`.

## IDENTITY / surrogate-key columns

Teradata `GENERATED ALWAYS AS IDENTITY` → Redshift `IDENTITY(seed, step)`:

```sql
-- Teradata
account_key INTEGER GENERATED ALWAYS AS IDENTITY (START WITH 1 INCREMENT BY 1)
-- Redshift
account_key INTEGER IDENTITY(1,1)
```

Two things that are **not** equivalent, and both matter:

- **Redshift identity values are not contiguous or monotonic.** Values are assigned per slice, so
  gaps and out-of-order assignment are normal. Never rely on the value as a row ordering or as a
  dense sequence.
- **A default load regenerates the keys.** If the source surrogate key is a join key — and on a
  star schema it usually is — a plain `COPY` into an `IDENTITY` column assigns *new* values and
  silently re-parents every fact row. **Preserve the source values with `EXPLICIT_IDS`** (see
  `data-migration-patterns.md` §4). This is a silent-divergence case: row counts and per-table
  aggregates all reconcile, and only cross-table joins are wrong.

## PERIOD type handling

No Redshift equivalent — split into two columns:

```sql
-- Teradata
CREATE TABLE employee (emp_id INTEGER, employment_period PERIOD(DATE));

-- Redshift
CREATE TABLE employee (
    emp_id INTEGER,
    employment_start_date DATE,
    employment_end_date DATE
);
```

## Decimal rounding difference

- **Teradata**: banker's rounding — `CAST(22.2345 AS DECIMAL(5,3))` → 22.234
- **Redshift**: standard rounding — `CAST(22.2345 AS DECIMAL(5,3))` → 22.235

This can cause data-validation mismatches; document it for the customer.

## Other notes

- Views: create with `WITH NO SCHEMA BINDING` so base tables can be dropped/recreated
  without dropping dependent views. Two requirements (verified): every table and view the body
  references must be **schema-qualified** (otherwise `All the relation names inside should be
  qualified when creating VIEW WITH NO SCHEMA BINDING`), and the body **cannot contain a recursive
  CTE** (`Recursive CTE is not supported yet in views with NO SCHEMA BINDING`). Keep a view that
  needs a recursive CTE schema-bound.
- COPY encodings: UTF8, UTF16, UTF16LE, UTF16BE, ISO88591 when this was written, as bare
  keywords (`ENCODING UTF16`), never quoted. Confirm the current list under `ENCODING` in the COPY
  [data conversion parameters](https://docs.aws.amazon.com/redshift/latest/dg/copy-parameters-data-conversion.html)
  reference before relying on it.
- Redshift default timezone is UTC (cannot be set at the database level; only per-user
  or via client tools).
