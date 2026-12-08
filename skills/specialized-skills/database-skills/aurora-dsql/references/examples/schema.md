# DSQL Examples: Schema Design

Part of [Aurora DSQL Implementation Examples](../dsql-examples.md).

---

## Schema Design: Table Creation

SHOULD use UUIDs with `gen_random_uuid()` for distributed write performance. Source: Adapted from the Liquibase migration sample listed at the [Aurora DSQL connectivity tools page](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html)

```sql
CREATE TABLE IF NOT EXISTS owner (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name VARCHAR(30) NOT NULL,
  city VARCHAR(80) NOT NULL,
  telephone VARCHAR(20)
);

CREATE TABLE IF NOT EXISTS orders (
  order_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id VARCHAR(255) NOT NULL,
  status VARCHAR(50) NOT NULL,
  tags JSONB,
  metadata JSON,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

Both `JSONB` and `JSON` are valid; pick by access pattern (see Schema Design Rules in `development-guide.md`).

---

## Schema Design: Index Creation

MUST use `CREATE INDEX ASYNC` (defaults: max 24 indexes per table including the primary key, 8 columns per index — verify via the AWS MCP Server's `aws___search_documentation` if available, or the [DSQL documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/): `aurora dsql index limits`). Source: Adapted from the Liquibase migration sample listed at the [Aurora DSQL connectivity tools page](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html)

```sql
CREATE INDEX ASYNC idx_owner_city ON owner(city);
CREATE INDEX ASYNC idx_orders_tenant ON orders(tenant_id);
CREATE INDEX ASYNC idx_orders_status ON orders(tenant_id, status);
```

---

## Schema Design: Column Modifications

MUST use a two-step process: `ADD COLUMN` cannot carry a `DEFAULT` or `NOT NULL`, so add the column
first, then backfill existing rows. `ALTER COLUMN SET DEFAULT` applies to new rows only, so set it
too when later inserts should pick the default up. Each statement runs in its own transaction, and
the backfill MUST be batched under the 3,000-row limit — see
[workflow-patterns.md](../workflow-patterns.md#pattern-3-safe-data-migration).

```sql
ALTER TABLE orders ADD COLUMN priority INTEGER;
ALTER TABLE orders ALTER COLUMN priority SET DEFAULT 0;

-- Repeat until it reports 0 rows; an unbounded UPDATE fails with
-- `transaction row limit exceeded`
UPDATE orders SET priority = 0
WHERE order_id IN (SELECT order_id FROM orders WHERE priority IS NULL LIMIT 1000);
```
