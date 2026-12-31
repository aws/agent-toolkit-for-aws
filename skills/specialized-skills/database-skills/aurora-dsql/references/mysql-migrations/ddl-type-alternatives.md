# MySQL to DSQL: Type Alternatives

Part of [MySQL to DSQL DDL Migration](ddl-operations.md). See [Common Verify & Swap Pattern](ddl-operations.md#common-verify--swap-pattern) for the shared migration end-pattern.

---

## ENUM Type Migration

**MySQL syntax:**

```sql
CREATE TABLE orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  status ENUM('pending', 'processing', 'shipped', 'delivered') NOT NULL
);
```

**DSQL equivalent using VARCHAR with CHECK:**

```sql
CREATE TABLE orders (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  status VARCHAR(255) NOT NULL CHECK (status IN ('pending', 'processing', 'shipped', 'delivered'))
);
```

### Migrating Existing ENUM Data

```sql
-- ENUM values are already stored as strings; direct copy is safe
INSERT INTO orders_new (id, status)
SELECT gen_random_uuid(), status
FROM orders;
```

For tables exceeding 3,000 rows, copy in batches — see [Batched Migration Pattern](ddl-batching.md).

---

## SET Type Migration

**MySQL syntax:**

```sql
CREATE TABLE user_preferences (
  id INT AUTO_INCREMENT PRIMARY KEY,
  permissions SET('read', 'write', 'delete', 'admin')
);
```

**MUST serialize into a single column. PREFER JSONB; MAY use TEXT when the value is opaque to the
database. ASK the user about query patterns:**

```sql
CREATE TABLE user_preferences (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  permissions JSONB  -- '["read","write","admin"]'; TEXT 'read,write,admin' is also valid
);
```

Unlike ENUM, the data copy is **not** a direct one. MySQL stores a SET as a comma-separated string, which is not valid JSON — copying `'read,write,admin'` straight into a `JSONB` column fails. MUST convert it to a JSON array during migration:

```sql
-- SET 'read,write,admin' -> JSONB ["read","write","admin"]
INSERT INTO user_preferences (id, permissions)
SELECT gen_random_uuid(),
       CASE
         WHEN src.permissions IS NULL THEN NULL          -- no value set
         WHEN src.permissions = ''    THEN '[]'::jsonb   -- empty SET, not [""]
         ELSE to_jsonb(string_to_array(src.permissions, ','))
       END
FROM source_table src;
```

For tables exceeding 3,000 rows, copy in batches — see [Batched Migration Pattern](ddl-batching.md).

The three cases are distinct and MUST stay distinct: a nullable SET column carries NULL (no value
set), `''` (the empty set), and a populated string. Collapsing NULL into `[]` loses that
distinction, so branch explicitly rather than relying on `COALESCE`.

A direct copy is valid only for the TEXT target, which preserves the source format as-is.

**Note:** Application layer MUST validate and parse SET values regardless of the column type. The
allowed values MAY also be enforced with a `CHECK` on a value derived from the column:
`CHECK (permissions <@ '["read","write","delete","admin"]'::jsonb)` for `JSONB`, or
`CHECK (string_to_array(permissions, ',') <@ ARRAY['read','write','delete','admin'])` for `TEXT`.
Declare it inline in `CREATE TABLE`; on an existing table, add it `NOT VALID` and then run
`ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` — see
[constraint-operations.md](../ddl-migrations/constraint-operations.md).

---

## ON UPDATE CURRENT_TIMESTAMP Migration

**MySQL syntax:**

```sql
CREATE TABLE records (
  id INT AUTO_INCREMENT PRIMARY KEY,
  data TEXT,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
```

**DSQL equivalent:**

```sql
CREATE TABLE records (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  data TEXT,
  updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);
```

**MUST explicitly set** `updated_at = CURRENT_TIMESTAMP` in every UPDATE statement to replicate `ON UPDATE CURRENT_TIMESTAMP` behavior:

```sql
UPDATE records SET data = 'new_value', updated_at = CURRENT_TIMESTAMP
WHERE id = 'record-uuid';
```

---

## FOREIGN KEY Migration

DSQL enforces foreign keys. Preserve the relationship rather than replacing it with an
application-layer check.

- Before cutover, run an orphan anti-join on the MySQL source and verify every referenced column
  set is backed by `PRIMARY KEY` or `UNIQUE`, not only a non-unique index. A successful DSQL
  `NOT VALID` add proves enforcement for new writes; it does not validate existing rows.
- Preserve the relationship and keep referenced/referencing column types compatible.
- Translate MySQL `ALTER TABLE ... DROP FOREIGN KEY` to
  `ALTER TABLE ... DROP CONSTRAINT`.
- InnoDB creates a referencing-side FK index implicitly. DSQL requires an explicit
  `CREATE INDEX ASYNC` when the access pattern needs that index.
- For post-creation adds, follow
  [Foreign Key Constraints](../foreign-keys.md#dsql-specific-ddl).
- For a tenant-scoped relationship where the database must enforce tenant equality, **MUST**
  include a non-null tenant key on both sides. Preserve ordinary foreign keys for shared or
  globally identified rows.
