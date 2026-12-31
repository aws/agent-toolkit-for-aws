# Stored Procedure & Macro Migration — Teradata → Redshift PL/pgSQL

## Stored procedure rules

| Teradata | Redshift PL/pgSQL | Notes |
|----------|-------------------|-------|
| REPLACE PROCEDURE | CREATE OR REPLACE PROCEDURE | Add `LANGUAGE plpgsql AS $$ … $$` |
| OUT param | OUT param | Redshift supports `OUT` (verified: `p(a INT, OUT b INT, OUT c VARCHAR)` called as `CALL p(3)` returns one row, `6, 'ok'`). Use `INOUT` only for a parameter the caller passes in and gets back, and for a returned `REFCURSOR` |
| SET var = ACTIVITY_COUNT | GET DIAGNOSTICS var = ROW_COUNT | Row count after DML. `var` must be a local variable: into an `OUT` or `INOUT` parameter, `GET DIAGNOSTICS` leaves the parameter unchanged (verified on Serverless), so assign the parameter afterwards (`c := var`) |
| DECLARE EXIT HANDLER FOR SQLEXCEPTION | `EXCEPTION WHEN OTHERS THEN` — and decide the procedure's transaction mode (see *Handlers and transaction mode* below) | In a default (atomic) procedure Redshift **re-throws the error after the handler runs** and rolls the call back, so a handler that recovers must be in a `NONATOMIC` procedure |
| DECLARE **CONTINUE** HANDLER FOR SQLEXCEPTION | `NONATOMIC` procedure + `EXCEPTION CONTINUE_HANDLER WHEN OTHERS THEN …` — **always flag** | The only form that resumes after the failing statement. A plain `EXCEPTION WHEN OTHERS` block **exits** its enclosing block, so it silently skips every statement after the first error; in an atomic procedure it also re-throws. `NONATOMIC` changes commit behaviour (each statement commits), so flag it for review |
| DECLARE CONTINUE HANDLER FOR **NOT FOUND** | Drive the loop with `FOR rec IN <cursor> LOOP` (plpgsql exits the FOR loop naturally), **or** test `FOUND` after each `FETCH` | The standard TD cursor-fetch idiom, so expect it in almost every real procedure. `SP_AML_SCREEN_LARGE_TXN` in the sample schema uses it. No handler and no `NONATOMIC` needed |
| DECLARE **CONTINUE** HANDLER FOR SQLSTATE `'<value>'` | `NONATOMIC` + `EXCEPTION CONTINUE_HANDLER WHEN OTHERS THEN IF <matches '<value>'> THEN … ELSE RAISE; END IF;` — **always flag** | Resumes after the failing statement, like Teradata. Verified on both engines with a divide-by-zero on a table row: TD and RS both log the handler row and run the next statement. See *Matching one SQLSTATE* below for `<matches>` |
| DECLARE **EXIT** HANDLER FOR SQLSTATE `'<value>'` | `NONATOMIC` + `EXCEPTION WHEN OTHERS THEN IF <matches '<value>'> THEN … ELSE RAISE; END IF;` | Leaves the enclosing block after the handler, like Teradata (verified on both: the statement after the error does not run). Keep CONTINUE and EXIT apart — a CONTINUE handler ported as a plain `WHEN OTHERS` silently skips the rest of the block |
| SQLSTATE matching (both rows above) | `WHEN OTHERS` + `IF … ELSE RAISE;` in a `NONATOMIC` procedure | Redshift plpgsql accepts **no** condition but `OTHERS` (verified: `WHEN division_by_zero` → `Only OTHERS is supported as an exception condition`; `WHEN SQLSTATE '22012'` → `SQLSTATE as exception condition is not supported`). `WHEN OTHERS` catches everything, so **re-raise every other state** with a bare `RAISE;` — without it the procedure silently absorbs errors the Teradata handler never caught. Bare `RAISE;` and `CONTINUE_HANDLER` are valid only in `NONATOMIC` (atomic: `RAISE statement with no level specified can only be used in NONATOMIC stored procedure`; `CONTINUE_HANDLER can only be used in NONATOMIC stored procedures`). Teradata requires the `CONTINUE`/`EXIT` keyword (`DECLARE HANDLER FOR SQLSTATE …` without it fails to compile, 5526) |
| SQLCODE | SQLERRM | Text message, no numeric code in RS |
| DEFAULT param_value | (remove) | DEFAULT not supported on RS params |
| FORMAT 'fmt' in params | (remove) | Not applicable |

## Handlers and transaction mode

Verified on Teradata 20.00.30.77 and Redshift Serverless, one insert before and one
after a statement that divides by zero:

| Source (Teradata) | Teradata result | Redshift form | Redshift result |
|---|---|---|---|
| `CONTINUE HANDLER FOR SQLEXCEPTION` | rows 1, 2; call succeeds | `NONATOMIC` + `EXCEPTION CONTINUE_HANDLER WHEN OTHERS` | rows 1, 2; call succeeds |
| `EXIT HANDLER` in a nested block, then one more insert | rows 1, 2; call succeeds | `NONATOMIC`, nested `BEGIN … EXCEPTION WHEN OTHERS … END;` | rows 1, 2; call succeeds |
| (same) | | the same sub-block in a **default (atomic)** procedure | **error re-thrown, call rolled back, 0 rows** |
| `EXIT HANDLER FOR SQLSTATE '23505'`, a different error occurs | error reaches the caller | `NONATOMIC`, `WHEN OTHERS … ELSE RAISE;` | error reaches the caller |

- **In an atomic procedure, handling an error does not recover from it.** Redshift runs the handler
  in a new transaction, commits it, and then re-throws the original error. A handler that only logs
  and re-raises (the template above) is fine atomic. A handler meant to recover — any Teradata
  CONTINUE handler, or an EXIT handler after which the procedure carries on — needs `NONATOMIC`.
- **`NONATOMIC` changes commit behaviour**: each statement outside an explicit `BEGIN … COMMIT`
  commits on its own. Wrap statements that must succeed or fail together in an explicit
  transaction, and **flag every procedure you make `NONATOMIC`** for review.
- `CONTINUE_HANDLER` / `EXIT_HANDLER` and bare `RAISE;` are valid only in `NONATOMIC` procedures.

### Matching one SQLSTATE

**Most data errors do not arrive with their standard SQLSTATE.** An error raised while a statement
runs on the compute nodes — any statement over a table — reaches the handler as `XX000`, with the
meaning only in `SQLERRM`. Verified on Serverless, logging `SQLSTATE` and `SQLERRM` from a
`WHEN OTHERS` handler:

| Error | Over a table row (compute nodes) | Constant-only statement (leader node) |
|---|---|---|
| divide by zero | `XX000` `Divide by zero` | `22012` `division by zero` |
| bad integer cast | `XX000` `Invalid digit, Value 'x', …` | `22P02` `invalid input syntax for integer` |
| value too long | `XX000` `Value too long for character type` | `22001` `value too long for type …` |
| missing table | `42P01` (raised while planning, so no compute-node variant) | `42P01` |

Teradata reports `22012` for the same divide-by-zero inside a procedure (verified), so a port that
tests only `SQLSTATE = '22012'` never matches on real data: the handler re-raises and the call
fails where Teradata carried on. Match on the state **or** the message, and keep the re-raise:

```sql
-- TD: DECLARE CONTINUE HANDLER FOR SQLSTATE '22012' INSERT INTO load_log VALUES ('ratio div0', …);
CREATE OR REPLACE PROCEDURE load_ratios() NONATOMIC LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO ratios SELECT acct_id, bal / txn_cnt FROM acct_stats;
  UPDATE load_ctl SET last_run = GETDATE() WHERE job = 'ratios';
EXCEPTION CONTINUE_HANDLER WHEN OTHERS THEN
  IF SQLSTATE = '22012' OR SQLERRM ILIKE '%divide by zero%' OR SQLERRM ILIKE '%division by zero%' THEN
    INSERT INTO load_log VALUES ('ratio div0', GETDATE());
  ELSE
    RAISE;
  END IF;
END;
$$;
```

Verified on both engines with one zero `txn_cnt`: the insert fails, the handler logs one row, and
`load_ctl` is still updated; a different error still reaches the caller. Message text is not a
contract, so **flag every message match** for review and test it against the real failure.

## Macro rules

**Classify the macro first** — it decides the target and whether the *caller* changes:

1. **Single-SELECT macro → `VIEW`** (or inline SQL) — preserves the returned result set; no caller change.
2. **Multi-statement, one result set → `PROCEDURE` returning a refcursor** (or a temp table the caller reads) — caller changes from `EXEC macro` to `CALL proc` + fetch; **flag in `manual_review.json`**.
3. **Multi-statement, *multiple* result sets → split into N single-cursor `PROCEDURE`s.** Redshift opens **only one cursor per session**, so one procedure cannot return several refcursors — emit one procedure per result set (verified on the acceptance run). **Flag in `manual_review.json`.**
4. **Multi-statement, no result set → `PROCEDURE`** (pattern below).

| Teradata | Redshift | Notes |
|----------|----------|-------|
| CREATE/REPLACE MACRO | CREATE OR REPLACE PROCEDURE | Macros don't exist in RS |
| :param binding | direct variable reference | PL/pgSQL uses names directly |
| DEFAULT values | (remove) | Not supported |
| EXEC macro_name | CALL procedure_name | Execution syntax |

## PL/pgSQL wrapper template

```sql
CREATE OR REPLACE PROCEDURE schema.procedure_name(
    IN p_param1 VARCHAR(100),
    INOUT p_param2 INTEGER
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_row_count INTEGER;
    v_error_msg VARCHAR(500);
BEGIN
    -- body

    GET DIAGNOSTICS v_row_count = ROW_COUNT;
    RAISE INFO 'Step 1 completed: % rows affected', v_row_count;

EXCEPTION WHEN OTHERS THEN
    v_error_msg := SQLERRM;
    RAISE EXCEPTION 'Procedure failed: %', v_error_msg;
END;
$$;
```

## Key paradigm shifts

- **Transaction model**: TD auto-commits each statement (outside BT/ET); Redshift
  atomic SPs (default) wrap everything in one transaction; non-atomic SPs auto-commit
  each DML/DDL outside BEGIN/COMMIT.
- **Error handling**: `SQLCODE` (numeric) → `SQLERRM` (text).
- **Logging**: prefer `RAISE INFO/NOTICE/WARNING` over INSERT into log tables (avoids
  table-level locking). Read the messages from `SYS_PROCEDURE_MESSAGES`. Before citing an `SVL_`
  view instead (`SVL_STORED_PROC_MESSAGES`, …), look it up in the
  [system-view migration map](https://docs.aws.amazon.com/redshift/latest/dg/sys_view_migration.html):
  a provisioned-only view fails on a Serverless workgroup, and the map names its SYS replacement.
  System views keep a short history, so copy messages you need to a permanent table daily.
- **Parameter defaults**: not supported — require all params at the call site.
- **Row count**: `ACTIVITY_COUNT` → `GET DIAGNOSTICS var = ROW_COUNT`, into a local variable, never straight into an `OUT`/`INOUT` parameter (see the mapping table).
- **Cursors**: similar syntax but different performance; prefer set-based rewrites.

## DECIMAL overflow prevention

`param * 0.8` (DECIMAL) can hit 128-bit overflow in Redshift. Cast first:

```sql
v_result := CAST(p_amount AS DECIMAL(38,10)) * 0.8;
```

## DATEADD returns TIMESTAMP

Redshift `DATEADD` returns TIMESTAMP even for DATE input. Cast when DATE is expected:

```sql
v_date := CAST(DATEADD(day, 30, v_date) AS DATE);
```

## Multi-statement macro pattern (type 2 — returns a result set)

```sql
-- Teradata macro (ends in a SELECT → returns rows to the caller)
REPLACE MACRO schema.my_macro (p_date DATE) AS (
    DELETE FROM staging WHERE load_date < :p_date;
    INSERT INTO staging SELECT * FROM source WHERE load_date = :p_date;
    SELECT COUNT(*) FROM staging WHERE load_date = :p_date;
);

-- Redshift procedure — return the result set via a refcursor (preserves semantics)
CREATE OR REPLACE PROCEDURE schema.my_macro(IN p_date DATE, INOUT rc REFCURSOR)
LANGUAGE plpgsql
AS $$
BEGIN
    DELETE FROM staging WHERE load_date < p_date;
    INSERT INTO staging SELECT * FROM source WHERE load_date = p_date;
    OPEN rc FOR SELECT COUNT(*) FROM staging WHERE load_date = p_date;
END;
$$;
-- caller:  BEGIN; CALL schema.my_macro(DATE '2026-01-01', 'rc'); FETCH ALL FROM rc; COMMIT;
```

> The earlier `RAISE INFO` form only *logs* the count — it does **not** return rows. Use the
> refcursor (or a temp table the caller reads), and **flag type-2 macros** in
> `manual_review.json` (caller changes from `EXEC` to `CALL` + fetch).
>
> **Multiple result sets:** Redshift allows **one open cursor per session**, so a macro that
> returns *several* result sets cannot become one procedure with N refcursors — **split it into
> N single-cursor procedures** (one per result set), each called separately. (On the acceptance
> run a 3-result-set AML macro became 3 procedures; a 2-result-set macro became 2.)
>
> **Measured consequence (live acceptance run).** One `EXEC` of a two-result-set macro was a
> single client round trip at **0.26s**. The converted form is two `CALL` + `FETCH` round trips
> at **1.05s** combined. Report this as what it is — an **orchestration change for the caller**,
> not a query-performance regression: the work per statement is unchanged, the cost is the extra
> round trips, and it does not amortize with a warm cache. Any caller that treated the macro as
> one atomic call needs its own transaction boundary decided explicitly.

## UDF conversion quick reference

| Teradata | Redshift |
|----------|----------|
| ORDERED_CONCAT | LISTAGG |
| INSTR | STRPOS or REGEXP_INSTR |
| STRTOK_SPLIT_TO_TABLE | `REGEXP_SUBSTR(s, '[^<delims>]+', 1, i)` for `i` in `1 .. REGEXP_COUNT(s, '[^<delims>]+')` (join a numbers table). Not `SPLIT_PART`, which counts the empty fields STRTOK skips (see `STRTOK` in `conversion-rules.md`) |
| Sel / Substr / Oreplace | SELECT / SUBSTRING / REPLACE |
| `FORMAT` phrase | Usually dropped; `TO_CHAR` with mapped codes only for text output (*`FORMAT` phrases* in `conversion-rules.md`) |
| P_INTERSECT | Custom UDF (PERIOD not supported) |
