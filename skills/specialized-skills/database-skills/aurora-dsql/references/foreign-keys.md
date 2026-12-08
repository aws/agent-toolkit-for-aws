# Foreign Key Constraints

Part of the [Aurora DSQL Skill](../SKILL.md). Aurora DSQL supports foreign key constraints with
familiar SQL syntax. Use foreign keys by default for database-enforced referential integrity.
Preserve foreign-key relationships during migration and translate only unsupported source syntax or
options.

The examples below assume execution via a Postgres driver (psycopg, pgx, etc.) using the
language-specific [DSQL Connector](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html),
or via [`scripts/psql-connect.sh`](../scripts/psql-connect.sh) for ad-hoc shells.

SHOULD confirm the supported clauses and options before generating DDL — verify via the AWS MCP
Server's `aws___search_documentation` if available, or check the
[DSQL documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/):
`aurora dsql foreign key constraints`.

## Table of Contents

1. [Default Pattern](#default-pattern)
2. [DSQL-Specific DDL](#dsql-specific-ddl)
3. [Operational Notes](#operational-notes)
4. [Table Recreation and Drops](#table-recreation-and-drops)
5. [Additional Resources](#additional-resources)

## Default Pattern

Create the referenced table before the referencing table and use standard `REFERENCES` or
`FOREIGN KEY ... REFERENCES` syntax. Use a unique referenced key and type-compatible referencing
columns.

```sql
-- Referenced table first (one DDL per transaction)
CREATE TABLE customers (
  tenant_id   VARCHAR(50) NOT NULL,
  customer_id UUID        NOT NULL,
  PRIMARY KEY (tenant_id, customer_id)
);

-- Referencing table, with the tenant key on both sides of the relationship
CREATE TABLE orders (
  tenant_id   VARCHAR(50) NOT NULL,
  order_id    UUID        NOT NULL DEFAULT gen_random_uuid(),
  customer_id UUID        NOT NULL,
  PRIMARY KEY (tenant_id, order_id),
  CONSTRAINT orders_customers_customer_fkey
    FOREIGN KEY (tenant_id, customer_id)
    REFERENCES customers (tenant_id, customer_id)
);
```

For a tenant-scoped relationship where the database must enforce tenant equality, the tenant key
**MUST** appear in both keys and be `NOT NULL` on both sides. Under the default `MATCH SIMPLE`,
optional relationship columns **MAY** remain nullable; a null relationship value means no
relationship. Use `MATCH FULL` when the application must reject partially populated composite keys.
Preserve ordinary foreign keys for shared or globally identified rows.

A foreign key enforces integrity, not caller authorization. Continue to scope every query by
`tenant_id` — see [Multi-Tenant Isolation](examples/patterns.md).

## DSQL-Specific DDL

### Add to an existing table

Post-creation foreign keys **MUST** use `NOT VALID`. The add is synchronous, applies to new writes
immediately, skips the existing-row scan, and returns no `job_id`.

When referenced uniqueness comes from `CREATE UNIQUE INDEX ASYNC`, wait until
`pg_index.indisvalid = true` before adding the foreign key.

```sql
ALTER TABLE orders
  ADD CONSTRAINT orders_customers_customer_fkey
  FOREIGN KEY (tenant_id, customer_id)
  REFERENCES customers (tenant_id, customer_id)
  NOT VALID;
```

### Validate existing rows

`ASYNC` is **REQUIRED** for `VALIDATE CONSTRAINT` and applies only to this statement.

```sql
ALTER TABLE ASYNC orders
  VALIDATE CONSTRAINT orders_customers_customer_fkey;
```

Capture the returned `job_id`, poll `sys.jobs` through `submitted`, `processing`, `completed`, or
`failed`, inspect `details` on failure, and verify the catalog state:

```python
import aurora_dsql_psycopg as dsql
from safe_query import build, literal
from psycopg.rows import dict_row
import time

# Poll on an autocommit connection — an open transaction freezes the sys.jobs snapshot.
# The connector defaults to sslmode=prefer, which does not verify the server
# certificate. Pass verify-full with the Amazon Root CA 1 file (download link in
# language.md); sslrootcert="system" fails with the psycopg binary wheel.
conn = dsql.connect(host, user=user, autocommit=True, row_factory=dict_row,
                    sslmode="verify-full", sslrootcert="AmazonRootCA1.pem")

job_id = conn.execute(
    "ALTER TABLE ASYNC orders VALIDATE CONSTRAINT orders_customers_customer_fkey"
).fetchall()[0]["job_id"]

deadline = time.monotonic() + 300
while True:
    job = conn.execute(build(
        "SELECT status, details FROM sys.jobs WHERE job_id = {job_id}",
        job_id=literal(job_id),
    )).fetchall()[0]
    if job["status"] == "completed":
        break
    if job["status"] == "failed":
        raise RuntimeError(f"Foreign key validation failed: {job['details']}")
    if time.monotonic() >= deadline:
        raise TimeoutError(f"Timed out waiting for validation job {job_id}")
    time.sleep(1)

validated = conn.execute(build(
    "SELECT convalidated FROM pg_constraint "
    "WHERE conrelid = 'orders'::regclass "
    "AND contype = 'f' "
    "AND conname = {constraint_name}",
    constraint_name=literal("orders_customers_customer_fkey"),
)).fetchall()[0]["convalidated"]
if not validated:
    raise RuntimeError("Validation job completed without validating the constraint")
```

Alternatively, `CALL sys.wait_for_job(<job_id>)` through an autocommit database client and require
its `succeeded` output to be true. It is a procedure, not a function, so `SELECT` raises
`sys.wait_for_job(unknown) is a procedure`. Use `sys.jobs` when the caller needs job status or
failure details.

## Operational Notes

- Use default `MATCH SIMPLE`, or use `MATCH FULL` to require all-null or all-non-null composite
  keys.
- **SHOULD** default to `NO ACTION`. Use `CASCADE`, `SET NULL`, or `SET DEFAULT` only when the user
  explicitly intends the behavior and confirms its impact. Choose deferrability to match the
  transaction's validation point.
- Use `DEFERRABLE` for circular relationships or ORM flush orders that cannot satisfy each foreign
  key statement-by-statement. Run `SET CONSTRAINTS` in the same explicit transaction as the related
  DML. Deferred violations surface at `COMMIT`.
- Use relationship-specific constraint names such as `orders_billing_customer_fkey`; qualify the
  table name when a schema is required.
- For tenant-scoped relationships, referential actions **MUST** preserve the tenant key and the
  resulting tuple **MUST** remain in the same tenant. Use the column-list form
  `ON DELETE SET NULL (customer_id)` — plain `SET NULL` nulls every column of the composite key,
  including the `NOT NULL` tenant column, and the delete fails with `23502`. The listed columns
  **MUST** themselves be nullable: the Default Pattern declares `orders.customer_id NOT NULL`, which
  makes the relationship mandatory, so `SET NULL` fails there with the same `23502` on
  `customer_id`. Declare the relationship column nullable to use `SET NULL`; otherwise use
  `NO ACTION`, `RESTRICT` or `CASCADE`.
- Foreign key checks perform reads. A transaction can fail with `40001` when a concurrent
  referenced-key change commits after the transaction's snapshot; retry the complete transaction.
- Cascading actions count toward transaction limits. A transaction may modify at most 3,000 rows and
  the parent row counts toward that, so one `ON DELETE CASCADE` delete reaches at most 2,999 children
  before `54000 transaction row limit exceeded`. **MUST** assess per-parent fan-out; use `NO ACTION`
  or `RESTRICT` and process children in bounded transactions when one parent can exceed the limit.
- `RESTRICT` and `NO ACTION` are not interchangeable on a `DEFERRABLE` constraint. `RESTRICT` fires
  at the statement even under `INITIALLY DEFERRED`; only `NO ACTION` defers its check to `COMMIT`.
- Surface foreign-key violation `23503` for relationship correction. Do not retry it — unlike
  `40001` it will not succeed on a second attempt.

## Table Recreation and Drops

Use `ALTER TABLE ... DROP CONSTRAINT` to remove a foreign key directly. Before dropping, confirm the
named constraint with `pg_constraint.contype = 'f'`, explain the loss of database enforcement, and
obtain confirmation.

When a table-recreation request involves foreign keys or dependent views, stop the generic pattern in
[ddl-migrations/overview.md](ddl-migrations/overview.md) and present a dedicated, user-approved
migration plan.

## Additional Resources

- [Working with foreign key constraints](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-foreign-key-constraints.html)
- [CREATE TABLE foreign key syntax](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/create-table-syntax-support.html#create-table-foreign-keys)
- [SET CONSTRAINTS](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/set-constraints-syntax-support.html)
