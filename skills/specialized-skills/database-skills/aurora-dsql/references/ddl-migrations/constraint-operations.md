# DDL Migrations: Constraint & Structural Operations

Step-by-step migration patterns for constraint changes, primary key modifications, and column transformations.

Adding and dropping a CHECK, UNIQUE or foreign-key constraint runs in place. Only primary key
changes need the Table Recreation Pattern.

**MUST read [overview.md](overview.md) first** for destructive operation warnings and the common verify & swap pattern.
For foreign keys, see [foreign-keys.md](../foreign-keys.md). The table-recreation examples
abbreviate unchanged schema; the replacement **MUST** preserve every unchanged column, key,
constraint, and default.

---

## ADD CHECK CONSTRAINT Migration

**Goal:** Add a CHECK constraint to an existing table.

`NOT VALID` is **REQUIRED** — without it DSQL rejects the statement with
`unsupported ALTER TABLE ADD CONSTRAINT statement`. The constraint applies to new writes
immediately; validating existing rows is a separate asynchronous step.

### Pre-Migration Validation

```sql
-- Validate all rows pass before adding; rows that fail surface at VALIDATE CONSTRAINT instead
SELECT COUNT(*) as invalid_count FROM target_table
WHERE NOT (check_condition);
```

### Migration Steps

#### Step 1: Add the constraint with NOT VALID

```sql
ALTER TABLE target_table ADD CONSTRAINT target_age_check CHECK (age >= 0) NOT VALID;
```

#### Step 2: Validate existing rows

`ASYNC` is **REQUIRED** for `VALIDATE CONSTRAINT`. Capture the returned `job_id` and poll
`sys.jobs` on an autocommit connection, exactly as in
[foreign-keys.md](../foreign-keys.md#validate-existing-rows).

```sql
ALTER TABLE ASYNC target_table VALIDATE CONSTRAINT target_age_check;
```

#### Step 3: Confirm the catalog state

```sql
SELECT conname, convalidated FROM pg_constraint
WHERE conrelid = 'target_table'::regclass AND contype = 'c';
```

A `failed` job leaves the constraint in place as `NOT VALID`, still enforcing new writes. Inspect
`sys.jobs.details`; repair rows only when it reports a violation (`check constraint "<name>" of
relation "<table>" is violated by some row`), then validate again — or drop the constraint.

---

## ADD UNIQUE CONSTRAINT Migration

**Goal:** Add a UNIQUE constraint to an existing table.

A UNIQUE constraint cannot be added directly, and cannot be marked `NOT VALID`
(`UNIQUE constraints cannot be marked NOT VALID`). Build the index first, then promote it.

### Pre-Migration Validation

```sql
-- Check for duplicates; the index build fails if any exist
SELECT target_column, COUNT(*) as cnt FROM target_table
GROUP BY target_column HAVING COUNT(*) > 1 LIMIT 10;
-- MUST ABORT if any duplicates exist
```

### Migration Steps

#### Step 1: Build the unique index

Capture the `job_id` and poll `sys.jobs` on an autocommit connection until it is `completed` or
`failed`, then confirm `indisvalid = true` before Step 2.

```sql
CREATE UNIQUE INDEX ASYNC target_email_key ON target_table (email);
SELECT status, details FROM sys.jobs WHERE job_id = '<job_id>';
SELECT indisvalid FROM pg_index WHERE indexrelid = 'target_email_key'::regclass;
```

A `failed` job (`found duplicate key(s) while validating index uniqueness`) leaves the index
`INVALID`, and it still rejects duplicate writes until it is dropped. Duplicates written during the
build cause this even after a clean pre-check. MUST obtain user confirmation before
`DROP INDEX target_email_key` and before removing the duplicates; then repeat this step to rebuild
the index.

#### Step 2: Promote it to a constraint

The index is renamed to the constraint name.

```sql
ALTER TABLE target_table ADD CONSTRAINT target_email_uq UNIQUE USING INDEX target_email_key;
```

---

## DROP CONSTRAINT Migration

**Goal:** Remove a CHECK, UNIQUE or foreign-key constraint from a table.

Runs in place, whether or not the constraint is validated. A UNIQUE constraint's backing index is
dropped with it. A primary key cannot be dropped
(`unsupported ALTER TABLE DROP CONSTRAINT statement`) — see
[MODIFY PRIMARY KEY Migration](#modify-primary-key-migration).

### Pre-Migration Validation

```sql
-- Identify droppable constraints: c = CHECK, u = UNIQUE, f = FOREIGN KEY.
-- Query pg_constraint rather than information_schema.table_constraints, which also
-- returns internal NOT NULL rows that are not droppable constraint names.
SELECT conname, contype, convalidated FROM pg_constraint
WHERE conrelid = 'target_table'::regclass AND contype IN ('c', 'u', 'f');
```

MUST explain the loss of database enforcement and obtain confirmation before dropping.

Before dropping a UNIQUE constraint that a foreign key references, verify that every retained
foreign key still has a valid referenced key, or obtain approval to remove those relationships.
DSQL rejects the plain drop (`cannot drop constraint ... because other objects depend on it`);
`DROP CONSTRAINT ... CASCADE` drops the referencing foreign keys with only a `NOTICE`.

### Migration Steps

```sql
ALTER TABLE target_table DROP CONSTRAINT target_email_uq;
```

---

## MODIFY PRIMARY KEY Migration

**Goal:** Change which column(s) form the primary key, or add one to a table that has none.

This is the one constraint operation that still needs table recreation. Both
`ALTER TABLE ... ADD PRIMARY KEY` and `DROP CONSTRAINT <pk_name>` are rejected with
`unsupported ALTER TABLE ADD CONSTRAINT statement` and
`unsupported ALTER TABLE DROP CONSTRAINT statement`.

### Pre-Migration Validation

**MUST validate new PK column has unique, non-null values.**

```sql
-- Check for duplicates
SELECT new_pk_column, COUNT(*) as cnt FROM target_table
GROUP BY new_pk_column HAVING COUNT(*) > 1 LIMIT 10;
-- MUST ABORT if any duplicates exist

-- Check for NULLs
SELECT COUNT(*) as null_count FROM target_table
WHERE new_pk_column IS NULL;
-- MUST ABORT if null_count > 0
```

For every retained FK that references the current primary-key columns, the replacement **MUST**
keep those columns covered by a `PRIMARY KEY` or `UNIQUE` constraint; otherwise re-adding the FK
fails with `there is no unique constraint matching given keys for referenced table`. Obtain explicit
approval before removing a relationship; **MUST** abort when a retained FK cannot be restored.

### Migration Steps

#### Step 1: Create new table with new primary key

```sql
CREATE TABLE target_table_new (
  new_pk_column UUID PRIMARY KEY,      -- New PK
  old_pk_column VARCHAR(255) UNIQUE,   -- Retain when inbound FKs reference the old key
  other_column TEXT
);
```

#### Step 2: Copy data

```sql
INSERT INTO target_table_new (new_pk_column, old_pk_column, other_column)
SELECT new_pk_column, old_pk_column, other_column
FROM target_table;
```

**Step 3: Verify and swap** (see [Common Pattern](overview.md#common-verify--swap-pattern))

---

## Column Transformations (Split/Merge)

Split and merge run in place: `ADD COLUMN`, backfill with an `UPDATE` (batched for tables over
3,000 rows; repeat it until it updates 0 rows), then `DROP COLUMN`, each in its own transaction. Use
the Table Recreation Pattern instead when a new column must be `NOT NULL` (`SET NOT NULL` is
rejected) or the source column is in the primary key (`cannot drop primary key column`). A view
that uses the source column blocks the `DROP COLUMN`.

Writers MUST switch to the new column(s), or pause, before the backfill, and the backfill MUST be
re-run right before the `DROP COLUMN`: a row written after the backfill keeps NULL new columns. MUST
obtain user confirmation before the `DROP COLUMN` — it cannot be undone.

### Split Column

**Goal:** Split one column into multiple (e.g., `full_name` → `first_name` + `last_name`).

```sql
ALTER TABLE target_table ADD COLUMN first_name VARCHAR(255);
ALTER TABLE target_table ADD COLUMN last_name VARCHAR(255);

-- Backfill in batches; last_name is NULL for a single-word name
UPDATE target_table
SET first_name = SPLIT_PART(full_name, ' ', 1),
    last_name = CASE WHEN POSITION(' ' IN full_name) > 0
                     THEN SUBSTRING(full_name FROM POSITION(' ' IN full_name) + 1) END
WHERE id IN (
  SELECT id FROM target_table WHERE first_name IS NULL AND full_name IS NOT NULL LIMIT 1000
);

ALTER TABLE target_table DROP COLUMN full_name;
```

### Merge Columns

**Goal:** Combine multiple columns into one (e.g., `first_name` + `last_name` → `display_name`).

```sql
ALTER TABLE target_table ADD COLUMN display_name VARCHAR(512);

-- Backfill in batches; display_name is NULL when both parts are NULL
UPDATE target_table
SET display_name = NULLIF(CONCAT_WS(' ', first_name, last_name), '')
WHERE id IN (
  SELECT id FROM target_table
  WHERE display_name IS NULL AND CONCAT_WS(' ', first_name, last_name) <> '' LIMIT 1000
);

ALTER TABLE target_table DROP COLUMN first_name;
ALTER TABLE target_table DROP COLUMN last_name;
```
