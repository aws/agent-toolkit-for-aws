# DSQL DDL Migration Guide - Overview

This guide provides the **Table Recreation Pattern** for schema modifications that require rebuilding tables.

For column-level operations, see [column-operations.md](column-operations.md).
For constraint and structural operations, see [constraint-operations.md](constraint-operations.md).
For batched migration patterns, see [batched-migration.md](batched-migration.md).

---

## CRITICAL: Destructive Operations Warning

**The Table Recreation Pattern involves DESTRUCTIVE operations that can result in DATA LOSS.**

Table recreation requires dropping the original table, which is **irreversible**. If any step fails after the original table is dropped, data may be permanently lost.

### Mandatory User Verification Requirements

Agents MUST obtain explicit user approval before executing migrations on live tables:

1. **MUST present the complete migration plan** to the user before any execution
2. **MUST clearly state** that this operation will DROP the original table
3. **MUST confirm** the user has a current backup or accepts the risk of data loss
4. **MUST verify with the user** at each checkpoint before proceeding:
   - Before creating the new table structure
   - Before beginning data migration
   - Before dropping the original table (CRITICAL CHECKPOINT)
   - Before renaming the new table
5. **MUST NOT proceed** with any destructive action without explicit user confirmation
6. **MUST recommend** performing migrations on non-production environments first

### Risk Acknowledgment

Before proceeding, the user MUST confirm:

- [ ] They understand this is a destructive operation
- [ ] They have a backup of the table data (or accept the risk)
- [ ] They approve the agent to execute each step with verification
- [ ] They understand the migration cannot be automatically rolled back after DROP TABLE

---

## Table Recreation Operations

The following ALTER TABLE operations MUST use the **Table Recreation Pattern**:

| Operation                 | Key Approach                                                     |
| ------------------------- | ---------------------------------------------------------------- |
| ALTER COLUMN TYPE         | Cast data type in SELECT                                         |
| ALTER COLUMN SET NOT NULL | Change constraint in new table definition                        |
| ADD PRIMARY KEY           | Define the PK in new table definition, validate uniqueness first |
| MODIFY PRIMARY KEY        | Define new PK, validate uniqueness first                         |

**Note:** The following operations ARE supported directly. Each is still subject to the
one-DDL-per-transaction rule — issue each as its own `psql -c` invocation (or its own
`BEGIN`/`COMMIT` block when scripted):

- `ALTER TABLE ... ADD COLUMN` - Add a new column. The column definition cannot carry a `DEFAULT`,
  `NOT NULL` or other constraint (`ALTER TABLE ADD COLUMN with constraint not supported`) — add the
  column, then set its default and backfill existing rows
- `ALTER TABLE ... DROP COLUMN` - Drop a column outside the primary key. Indexes on the column are
  dropped with it, and a view that uses the column blocks the drop — see
  [column-operations.md](column-operations.md#drop-column-migration)
- `ALTER TABLE ... ALTER COLUMN ... SET DEFAULT` / `DROP DEFAULT` - Change the default for new rows
- `ALTER TABLE ... ALTER COLUMN ... DROP NOT NULL` - Make a column nullable
- `ALTER TABLE ... ADD CONSTRAINT ... CHECK (...) NOT VALID` - Add a check constraint; `CHECK` and
  `FOREIGN KEY` constraints added without `NOT VALID` are rejected
- `ALTER TABLE ... ADD CONSTRAINT ... FOREIGN KEY ... NOT VALID` - See
  [foreign-keys.md](../foreign-keys.md)
- `ALTER TABLE ... ADD CONSTRAINT ... UNIQUE USING INDEX` - Promote an index built with
  `CREATE UNIQUE INDEX ASYNC`
- `ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` - Validate existing rows against a `NOT VALID`
  constraint
- `ALTER TABLE ... DROP CONSTRAINT` - Drop a CHECK, UNIQUE, or foreign-key constraint
- `ALTER TABLE ... RENAME COLUMN` - Rename a column
- `ALTER TABLE ... RENAME TO` - Rename a table
- Split/Merge columns - `ADD COLUMN`, a batched `UPDATE`, then `DROP COLUMN`; use the Table
  Recreation Pattern only when a new column must be `NOT NULL` or the source column is in the primary
  key — see [constraint-operations.md](constraint-operations.md#column-transformations-splitmerge)

---

## CREATE INDEX ASYNC Syntax (DSQL)

DSQL accepts a narrow subset of standard PostgreSQL `CREATE INDEX` syntax. The skill enforces
`CREATE INDEX ASYNC` everywhere; additional clauses behave as follows (validated against a live
DSQL cluster). Clause support can change — verify via the AWS MCP Server's
`aws___search_documentation` if available (`aurora dsql create index syntax`), or read the
[CREATE INDEX reference](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/create-index-syntax-support.html)
directly:

| Clause                                | DSQL behavior                                                                                 |
| ------------------------------------- | --------------------------------------------------------------------------------------------- |
| `IF NOT EXISTS`                       | Accepted                                                                                      |
| `INCLUDE (<columns>)`                 | Accepted (covering indexes)                                                                   |
| `UNIQUE` (`CREATE UNIQUE INDEX ASYNC`)| Accepted                                                                                      |
| `USING <method>` (btree/hash/gin/...) | **Rejected**: `ERROR: USING not supported for CREATE INDEX` — DSQL is btree-only              |
| `WHERE <predicate>`                   | Accepted (partial indexes) — the planner uses one only when the query's filter implies the predicate |
| `(<expression>)`                      | Accepted when every function in it is `IMMUTABLE`; otherwise `ERROR: functions in index expression must be marked IMMUTABLE` (`42P17`). For a `timestamptz` column, use `(col AT TIME ZONE 'UTC')::date`, not `col::date` |
| `<column> <opclass>` (e.g. `text_pattern_ops`) | **Rejected**: `ERROR: opclass not supported for index keys`                          |
| `CONCURRENTLY`                        | **Rejected**: `ERROR: CONCURRENTLY not supported for CREATE INDEX` — use `ASYNC` instead (non-blocking by design) |

Without `ASYNC`, DSQL rejects with `ERROR: unsupported mode. please use CREATE INDEX ASYNC.` —
useful to grep for in failure logs.

If the migration source (e.g., a vanilla PostgreSQL dump) relies on non-btree access methods or
operator classes, the index MUST be rewritten. Document the workaround in the migration plan.

---

## Table Recreation Pattern Overview

MUST follow this sequence with user verification at each step:

1. **Plan & Confirm** - MUST present migration plan and obtain user approval to proceed
2. **Inspect dependencies** - Check for inbound foreign keys and dependent views. If either exists,
   MUST stop this pattern and present a dedicated, user-approved migration plan (see
   [foreign-keys.md](../foreign-keys.md#table-recreation-and-drops)); MUST NOT use
   `DROP TABLE ... CASCADE` to bypass them
3. **Validate** - Check data compatibility with new structure; MUST report findings to user
4. **Create** - Create new table with desired structure, preserving every unchanged column, key,
   constraint, default, and identity column; MUST verify with user before execution. Keep an
   identity column's `GENERATED ALWAYS` or `BY DEFAULT` and its `CACHE`, which
   `information_schema.columns.data_type` does not show: read `pg_attribute.attidentity` and
   `pg_sequences.cache_size`
5. **Migrate** - Stop writes to the table, then copy data (batched for tables > 3,000 rows); MUST
   report progress to user
6. **Verify** - Confirm row counts and primary-key sets match; MUST present comparison to user
7. **Swap** - CRITICAL: MUST obtain explicit user confirmation before DROP TABLE
8. **Re-index** - Recreate indexes using ASYNC and wait for `indisvalid = true` before resuming
   writes; MUST confirm completion with user

### Transaction Rules

Defaults below; verify against the live limits via the AWS MCP Server's `aws___search_documentation` if available (`aurora dsql transaction limits`), or read the [DSQL documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/) directly:

- **MUST batch** migrations exceeding 3,000 row mutations
- **PREFER batches of 500-1,000 rows** for optimal throughput
- **MUST respect** 10 MiB data size per transaction
- **MUST respect** 5-minute transaction duration

---

## Common Verify & Swap Pattern

All migrations end with this pattern (referenced in [column-operations.md](column-operations.md) and [constraint-operations.md](constraint-operations.md)).

**CRITICAL: MUST obtain explicit user confirmation before DROP TABLE step.**

Stop writes to the target table before the copy (Migrate) and keep them stopped until the indexes
are rebuilt. DSQL rejects `LOCK TABLE` (`unsupported statement: Lock`), so pause writers in the
application and let in-flight write transactions finish (at most 5 minutes) before copying. Counts
and primary-key sets only prove the copy is complete when the source did not change during it: a
row updated after it was copied passes both checks.

For an identity column, copy with `INSERT ... OVERRIDING SYSTEM VALUE SELECT ...` (required for
`GENERATED ALWAYS`) and move the new sequence past the copied ids before writes resume (below).

```sql
-- MUST verify counts match
SELECT COUNT(*) FROM target_table;
SELECT COUNT(*) FROM target_table_new;

-- MUST verify primary-key sets match (both queries return no rows)
SELECT id FROM target_table EXCEPT SELECT id FROM target_table_new;
SELECT id FROM target_table_new EXCEPT SELECT id FROM target_table;

-- CHECKPOINT: MUST present count comparison to user and obtain confirmation
-- Agent MUST display: "Original table has X rows, new table has Y rows.
-- Proceeding will DROP the original table. This action is IRREVERSIBLE.
-- Do you want to proceed? (yes/no)"
-- MUST NOT proceed without explicit "yes" confirmation

-- MUST copy privileges and ownership to the new table before the DROP,
-- which discards the original's GRANTs. Read the full ACL and the owner;
-- information_schema.role_table_grants omits grants admin is not party to:
SELECT pg_get_userbyid(a.grantee) AS grantee, a.privilege_type, a.is_grantable
FROM pg_class c, LATERAL aclexplode(c.relacl) a
WHERE c.oid = 'public.target_table'::regclass;
SELECT pg_get_userbyid(relowner) AS owner FROM pg_class
WHERE oid = 'public.target_table'::regclass;
-- No ACL rows means only the owner's default privileges. Re-apply each grant
-- to target_table_new (WITH GRANT OPTION where is_grantable is true).
-- Each GRANT, ALTER and REVOKE below MUST run in its own transaction (DSQL:
-- one DDL per transaction). Run as separate `psql-connect.sh --admin --command` calls:
GRANT SELECT, INSERT ON target_table_new TO app_role;
-- Tables in public stay owned by admin: DSQL rejects OWNER TO another role there
-- (permission denied for schema public) and rejects GRANT CREATE ON SCHEMA public.
-- In a user schema, an owner other than admin needs CREATE on it
-- (GRANT CREATE ON SCHEMA app TO app_owner), and admin needs the owner role first,
-- kept until the last step below (the rename, setval and indexes need it):
GRANT app_owner TO admin;
ALTER TABLE app.target_table_new OWNER TO app_owner;

-- MUST swap tables (DESTRUCTIVE - requires user confirmation above).
-- Each DDL below MUST run in its own transaction (DSQL: one DDL per
-- transaction). Run as separate `psql-connect.sh --admin --command` calls,
-- or as separate transactions in your driver:
DROP TABLE target_table;
ALTER TABLE target_table_new RENAME TO target_table;

-- MUST, for an identity column: move the sequence past the copied ids, or the next
-- insert fails with a duplicate key (23505). For a descending identity (negative
-- increment_by in pg_sequences), use min(id) instead of max(id), and <= below.
SELECT setval(pg_get_serial_sequence('target_table', 'id'),
              (SELECT max(id) FROM target_table));
-- MUST return true before writes resume (the last value is NULL until setval runs):
SELECT coalesce(pg_sequence_last_value(pg_get_serial_sequence('target_table', 'id')::regclass), 0)
       >= (SELECT max(id) FROM target_table) AS sequence_ahead;

-- MUST recreate indexes (each in its own transaction; CREATE INDEX ASYNC
-- is non-blocking and required by DSQL):
CREATE INDEX ASYNC idx_target_tenant ON target_table(tenant_id);

-- MUST wait until every index reports indisvalid = true, then resume writes:
SELECT indexrelid::regclass AS index_name, indisvalid
FROM pg_index WHERE indrelid = 'target_table'::regclass;

-- Owner moved above only: drop admin's membership last.
REVOKE app_owner FROM admin;
```

### Recovery — Row Counts Do Not Match

When `target_table_new` has fewer rows than `target_table`, treat the migration as incomplete.
The original table still holds the authoritative data, so recovery is always possible — **MUST NOT**
proceed with `DROP TABLE` until the counts agree.

1. **Diagnose** — find the missing rows (for cursor-based migrations, query `target_table` for IDs
   with no match in `target_table_new`, as in the `NOT EXISTS` query below; for OFFSET-based, check
   which batch dropped rows by re-running the SELECT portion of each batch and comparing counts).
2. **Retry the missing batches** — insert only the gap rows into `target_table_new`. Filter out
   already-migrated rows to avoid PK collisions (which would roll back the entire batch):

   ```sql
   -- Works for any key type; repeat until it inserts 0 rows. OVERRIDING SYSTEM VALUE
   -- is required for a GENERATED ALWAYS identity id and harmless without one.
   INSERT INTO target_table_new (id, col1, col2)
   OVERRIDING SYSTEM VALUE
   SELECT id, col1, col2 FROM target_table
   WHERE NOT EXISTS (
     SELECT 1 FROM target_table_new WHERE target_table_new.id = target_table.id
   )
   ORDER BY id LIMIT 1000;
   ```

3. **If a type cast or constraint rejected rows** — migration cannot complete until the data is
   reconciled. Fix the source data in `target_table` (or adjust the new table's constraint),
   then re-run the missing batches.
4. **Escape hatch** — if diagnosis stalls, drop `target_table_new` and restart the migration
   from a clean slate. The original table is untouched, so no data is at risk.

Re-run the count comparison after each retry. Only proceed to `DROP TABLE` once
`COUNT(*)` matches exactly.

---

## Best Practices Summary

### User Verification (CRITICAL)

- **MUST present** complete migration plan to user before any execution
- **MUST obtain** explicit user confirmation before DROP TABLE operations
- **MUST verify** with user at each checkpoint during migration
- **MUST NOT** proceed with destructive actions without explicit user approval
- **MUST recommend** testing migrations on non-production data first
- **MUST confirm** user has backup or accepts data loss risk

### Technical Requirements

- **MUST validate** data compatibility before type changes
- **MUST batch** tables exceeding 3,000 rows
- **MUST verify** row counts before and after migration
- **MUST recreate** indexes after table swap using ASYNC
- **MUST NOT** drop original table until new table is verified
- **PREFER** cursor-based batching for very large tables
- **PREFER** batches of 500-1,000 rows for optimal throughput
