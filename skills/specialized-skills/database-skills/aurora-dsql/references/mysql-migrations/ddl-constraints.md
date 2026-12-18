# MySQL to DSQL: NULL and DEFAULT Constraints

Part of [MySQL to DSQL DDL Migration](ddl-operations.md). See [Common Verify & Swap Pattern](ddl-operations.md#common-verify--swap-pattern) for the shared migration end-pattern.

---

## ALTER COLUMN SET/DROP NOT NULL Migration

**MySQL syntax:**

```sql
ALTER TABLE table_name MODIFY COLUMN column_name datatype NOT NULL;
ALTER TABLE table_name MODIFY COLUMN column_name datatype NULL;
```

**DSQL:** dropping the constraint is direct —
`ALTER TABLE table_name ALTER COLUMN column_name DROP NOT NULL`. Adding it MUST use the
**Table Recreation Pattern**: `SET NOT NULL` is rejected with
`unsupported ALTER TABLE ALTER COLUMN ... SET NOT NULL statement`.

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

**Step 3: Verify and swap** (see [Common Pattern](ddl-operations.md#common-verify--swap-pattern))

---

## ALTER COLUMN SET/DROP DEFAULT Migration

**MySQL syntax:**

```sql
ALTER TABLE table_name ALTER COLUMN column_name SET DEFAULT value;
ALTER TABLE table_name ALTER COLUMN column_name DROP DEFAULT;
```

**DSQL:** both are supported directly, with the same syntax. They apply only to rows inserted
afterwards; existing rows keep their values, so backfill them in batches when they need the new
default — see [column-operations.md](../ddl-migrations/column-operations.md#alter-column-setdrop-default-migration).

### Migration Steps

```sql
-- To set a default:
ALTER TABLE target_table ALTER COLUMN status SET DEFAULT 'pending';

-- To drop a default:
ALTER TABLE target_table ALTER COLUMN status DROP DEFAULT;
```
