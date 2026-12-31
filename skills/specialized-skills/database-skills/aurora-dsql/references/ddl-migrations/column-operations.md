# DDL Migrations: Column Operations

Step-by-step migration patterns for column-level changes. `DROP COLUMN`, `SET`/`DROP DEFAULT` and
`DROP NOT NULL` run in place; `ALTER COLUMN TYPE` and `SET NOT NULL` use the Table Recreation Pattern.

**MUST read [overview.md](overview.md) first** for destructive operation warnings and the common verify & swap pattern.
The table-recreation examples abbreviate unchanged schema; the replacement **MUST** preserve every
unchanged column, key, constraint, and default.

---

## DROP COLUMN Migration

**Goal:** Remove a column from an existing table.

`DROP COLUMN` runs in place, with no table recreation. Indexes on the column are dropped with it. A
view that uses the column blocks the drop (`cannot drop column ... because other objects depend on
it`), and a primary key column cannot be dropped — changing the key is a
[MODIFY PRIMARY KEY Migration](constraint-operations.md#modify-primary-key-migration).

### Pre-Migration Validation

```sql
SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_name = 'target_table' ORDER BY ordinal_position;
-- Indexes that will be dropped with the column
SELECT i.relname AS indexname, pg_get_indexdef(i.oid) AS indexdef
FROM pg_depend d
JOIN pg_index x ON x.indexrelid = d.objid
JOIN pg_class i ON i.oid = x.indexrelid
JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
WHERE d.classid = 'pg_class'::regclass AND d.refobjid = 'target_table'::regclass
  AND a.attname = 'dropped_column';
```

MUST show the user the column and any index that uses it, and obtain confirmation before dropping —
the drop cannot be undone.

### Migration Steps

```sql
ALTER TABLE target_table DROP COLUMN dropped_column;
```

---

## ALTER COLUMN TYPE Migration

**Goal:** Change a column's data type.

### Pre-Migration Validation

**MUST validate data compatibility BEFORE migration** to prevent data loss.

```sql
-- Example: VARCHAR to INTEGER - check for values the cast rejects (non-numeric or out of range)
SELECT COUNT(*) as invalid_count FROM target_table
WHERE column_to_change IS NOT NULL AND NOT pg_input_is_valid(column_to_change, 'integer');
-- MUST abort if invalid_count > 0

-- Show problematic rows
SELECT id, column_to_change FROM target_table
WHERE column_to_change IS NOT NULL AND NOT pg_input_is_valid(column_to_change, 'integer') LIMIT 100;
```

### Data Type Compatibility Matrix

| From Type | To Type    | Validation                                              |
| --------- | ---------- | ------------------------------------------------------- |
| VARCHAR   | INTEGER    | MUST validate with `pg_input_is_valid(col, 'integer')`  |
| VARCHAR   | BOOLEAN    | MUST validate values are 'true'/'false'/'t'/'f'/'1'/'0' |
| INTEGER   | VARCHAR    | Safe conversion                                         |
| TEXT      | VARCHAR(n) | MUST validate max length ≤ n                            |
| TIMESTAMP | DATE       | Safe (truncates time)                                   |
| INTEGER   | DECIMAL    | Safe conversion                                         |

### Migration Steps

#### Step 1: Create new table with changed type

```sql
CREATE TABLE target_table_new (
  id UUID PRIMARY KEY,
  converted_column INTEGER,  -- Changed from VARCHAR
  other_column TEXT
);
```

#### Step 2: Copy data with type casting

```sql
INSERT INTO target_table_new (id, converted_column, other_column)
SELECT id, CAST(converted_column AS INTEGER), other_column
FROM target_table;
```

For `TEXT` → `VARCHAR(n)`, copy the column without a cast: assignment raises
`value too long for type character varying(n)`, while `CAST(... AS VARCHAR(n))` silently truncates.

**Step 3: Verify and swap** (see [Common Pattern](overview.md#common-verify--swap-pattern))

---

## ALTER COLUMN SET/DROP NOT NULL Migration

**Goal:** Change a column's nullability constraint.

`DROP NOT NULL` runs in place: `ALTER TABLE target_table ALTER COLUMN target_column DROP NOT NULL;`.
`SET NOT NULL` is rejected (`unsupported ALTER TABLE ALTER COLUMN ... SET NOT NULL statement`) and
uses the Table Recreation steps below.

### Pre-Migration Validation (for SET NOT NULL)

```sql
SELECT COUNT(*) as null_count FROM target_table
WHERE target_column IS NULL;
-- MUST ABORT if null_count > 0, or plan to provide default values
```

### Migration Steps

#### Step 1: Create new table with changed constraint

```sql
CREATE TABLE target_table_new (
  id UUID PRIMARY KEY,
  target_column VARCHAR(255) NOT NULL,  -- Changed from nullable
  other_column TEXT
);
```

#### Step 2: Copy data (with default for NULLs if needed)

```sql
INSERT INTO target_table_new (id, target_column, other_column)
SELECT id, COALESCE(target_column, 'default_value'), other_column
FROM target_table;
```

**Step 3: Verify and swap** (see [Common Pattern](overview.md#common-verify--swap-pattern))

---

## ALTER COLUMN SET/DROP DEFAULT Migration

**Goal:** Add or remove a default value for a column.

Both run in place and apply only to rows inserted afterwards; existing rows keep their values.
Backfill existing rows in batches if they need the new default — see
[Pattern 3: Safe Data Migration](../workflow-patterns.md#pattern-3-safe-data-migration).

### Pre-Migration Validation

```sql
SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_name = 'target_table' ORDER BY ordinal_position;
-- Identify current column definition and any existing defaults
```

### Migration Steps

```sql
-- To set a default:
ALTER TABLE target_table ALTER COLUMN status SET DEFAULT 'pending';

-- To drop a default:
ALTER TABLE target_table ALTER COLUMN status DROP DEFAULT;
```
