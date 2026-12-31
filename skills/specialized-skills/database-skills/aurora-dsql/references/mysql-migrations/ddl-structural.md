# MySQL to DSQL: Structural Changes

Part of [MySQL to DSQL DDL Migration](ddl-operations.md). See [Common Verify & Swap Pattern](ddl-operations.md#common-verify--swap-pattern) for the shared migration end-pattern, which applies to the primary key migration below.

---

## ADD/DROP CONSTRAINT Migration

**MySQL syntax:**

```sql
ALTER TABLE table_name ADD CONSTRAINT constraint_name UNIQUE (column_name);
ALTER TABLE table_name ADD CONSTRAINT constraint_name CHECK (condition);
ALTER TABLE table_name DROP CONSTRAINT constraint_name;
-- or MySQL-specific:
ALTER TABLE table_name DROP INDEX index_name;
ALTER TABLE table_name DROP CHECK constraint_name;
```

**DSQL:** supported directly for CHECK, UNIQUE and foreign-key constraints — no table recreation.
The syntax differs per constraint type, so see
[constraint-operations.md](../ddl-migrations/constraint-operations.md) for the full patterns: a CHECK
constraint MUST be added `NOT VALID` and then validated with `ALTER TABLE ASYNC`, and a UNIQUE
constraint MUST be built as a `CREATE UNIQUE INDEX ASYNC` and promoted with
`ADD CONSTRAINT ... UNIQUE USING INDEX`. For foreign keys see
[foreign-keys.md](../foreign-keys.md). MySQL's `DROP CHECK` becomes `ALTER TABLE ... DROP CONSTRAINT`.
MySQL's `DROP INDEX` becomes `DROP INDEX name`, unless `pg_constraint` shows the index backs a
UNIQUE constraint — then use `DROP CONSTRAINT`, since `DROP INDEX` fails with
`cannot drop index ... because constraint ... requires it`.

### Pre-Migration Validation (for ADD CONSTRAINT)

**MUST validate existing data satisfies the new constraint.**

```sql
-- For UNIQUE constraint: check for duplicates; the index build fails if any exist
SELECT target_column, COUNT(*) as cnt FROM target_table
GROUP BY target_column HAVING COUNT(*) > 1 LIMIT 10;

-- For CHECK constraint: validate all rows pass before adding
SELECT COUNT(*) as invalid_count FROM target_table
WHERE NOT (check_condition);
```

### Migration Steps

```sql
-- CHECK: add NOT VALID, then validate existing rows asynchronously
ALTER TABLE target_table ADD CONSTRAINT target_age_check CHECK (age >= 0) NOT VALID;
ALTER TABLE ASYNC target_table VALIDATE CONSTRAINT target_age_check;

-- UNIQUE: build the index, wait for its job to complete and indisvalid = true, then promote it
CREATE UNIQUE INDEX ASYNC target_email_key ON target_table (email);
-- Poll on an autocommit connection, using the job_id the CREATE returned, until completed:
SELECT status, details FROM sys.jobs WHERE job_id = '<job_id>';
SELECT indisvalid FROM pg_index WHERE indexrelid = 'target_email_key'::regclass;  -- MUST be true
ALTER TABLE target_table ADD CONSTRAINT target_email_uq UNIQUE USING INDEX target_email_key;

-- DROP: in place, for CHECK, UNIQUE and foreign-key constraints. Find the name in
-- pg_constraint (contype c, u, f) — information_schema also lists internal NOT NULL rows.
ALTER TABLE target_table DROP CONSTRAINT target_email_uq;
```

For UNIQUE, a failed build and how to recover are covered in
[constraint-operations.md](../ddl-migrations/constraint-operations.md#add-unique-constraint-migration).

---

## MODIFY PRIMARY KEY Migration

**MySQL syntax:**

```sql
ALTER TABLE table_name DROP PRIMARY KEY, ADD PRIMARY KEY (new_column);
```

**DSQL:** MUST use **Table Recreation Pattern** — both `ADD PRIMARY KEY` and `DROP CONSTRAINT` on a
primary key are rejected.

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

**Step 3: Verify and swap** (see [Common Pattern](ddl-operations.md#common-verify--swap-pattern))
