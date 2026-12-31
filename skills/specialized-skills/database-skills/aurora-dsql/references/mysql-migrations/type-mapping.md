# MySQL to DSQL Migration: Type Mapping & Feature Alternatives

This guide provides migration patterns for converting MySQL DDL operations to Aurora DSQL-compatible equivalents, including the **Table Recreation Pattern** for schema modifications that require rebuilding tables.

For DDL operation details, see [ddl-operations.md](ddl-operations.md). For a full migration example, see [full-example.md](full-example.md).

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

## MySQL Data Type Mapping to DSQL

Map MySQL data types to their DSQL equivalents.

### Numeric Types

| MySQL Type                  | DSQL Equivalent                                 | Notes                                                  |
| --------------------------- | ----------------------------------------------- | ------------------------------------------------------ |
| TINYINT                     | SMALLINT                                        | DSQL has no TINYINT; SMALLINT is smallest integer type |
| SMALLINT                    | SMALLINT                                        | Direct equivalent                                      |
| MEDIUMINT                   | INTEGER                                         | DSQL has no MEDIUMINT; use INTEGER                     |
| INT / INTEGER               | INTEGER                                         | Direct equivalent                                      |
| BIGINT                      | BIGINT                                          | Direct equivalent                                      |
| TINYINT(1)                  | BOOLEAN                                         | MySQL convention for booleans maps to native BOOLEAN   |
| FLOAT                       | REAL                                            | Direct equivalent                                      |
| DOUBLE                      | DOUBLE PRECISION                                | Direct equivalent                                      |
| DECIMAL(p,s) / NUMERIC(p,s) | DECIMAL(p,s) / NUMERIC(p,s)                     | Direct equivalent                                      |
| BIT(1)                      | BOOLEAN                                         | Single bit maps to BOOLEAN                             |
| BIT(n)                      | BYTEA                                           | Multi-bit maps to BYTEA                                |
| UNSIGNED integers           | Use next-larger signed type or CHECK constraint | DSQL has no UNSIGNED; use CHECK (col >= 0)             |

### String Types

| MySQL Type        | DSQL Equivalent                    | Notes                                                                                    |
| ----------------- | ---------------------------------- | ---------------------------------------------------------------------------------------- |
| CHAR(n)           | CHAR(n)                            | Direct equivalent                                                                        |
| VARCHAR(n)        | VARCHAR(n)                         | Direct equivalent                                                                        |
| TINYTEXT          | TEXT                               | DSQL uses TEXT for all unbounded strings                                                 |
| TEXT              | TEXT                               | Direct equivalent                                                                        |
| MEDIUMTEXT        | TEXT                               | TEXT holds 1 MiB per value after compression (about 1 MiB raw if incompressible); check the source's `MAX(LENGTH(col))` and move larger values to S3 — see [limits](../limits-and-error-codes.md) |
| LONGTEXT          | TEXT                               | TEXT holds 1 MiB per value after compression (about 1 MiB raw if incompressible); check the source's `MAX(LENGTH(col))` and move larger values to S3 — see [limits](../limits-and-error-codes.md) |
| ENUM('a','b','c') | VARCHAR(255) with CHECK constraint | See [ENUM Migration](ddl-type-alternatives.md#enum-type-migration)                              |
| SET('a','b','c')  | JSONB (PREFERRED) or TEXT          | PREFER JSONB; MAY use TEXT for opaque columns; see [SET Migration](ddl-type-alternatives.md#set-type-migration) |

### Date/Time Types

| MySQL Type | DSQL Equivalent | Notes                                                            |
| ---------- | --------------- | ---------------------------------------------------------------- |
| DATE       | DATE            | Direct equivalent                                                |
| DATETIME   | TIMESTAMP       | DATETIME maps to TIMESTAMP                                       |
| TIMESTAMP  | TIMESTAMPTZ     | MySQL TIMESTAMP is stored as UTC; a plain TIMESTAMP default stores session-local time. ASK the user if the app relies on naive values. MUST manage auto-updates in application layer |
| TIME       | TIME or INTERVAL | TIME for time of day (00:00:00–24:00:00); INTERVAL for durations (MySQL allows ±838:59:59). INTERVAL cannot be indexed; use BIGINT seconds for an indexed duration |
| YEAR       | INTEGER         | Store as 4-digit integer                                         |

### Binary Types

| MySQL Type   | DSQL Equivalent | Notes                               |
| ------------ | --------------- | ----------------------------------- |
| BINARY(n)    | BYTEA           | DSQL uses BYTEA for binary data     |
| VARBINARY(n) | BYTEA           | DSQL uses BYTEA for binary data     |
| TINYBLOB     | BYTEA           | DSQL uses BYTEA for all binary data |
| BLOB         | BYTEA           | DSQL uses BYTEA for all binary data |
| MEDIUMBLOB   | BYTEA           | BYTEA is a hard 1 MiB raw limit per value (not compressed); check the source's `MAX(LENGTH(col))` and move larger values to S3 — see [limits](../limits-and-error-codes.md) |
| LONGBLOB     | BYTEA           | BYTEA is a hard 1 MiB raw limit per value (not compressed); check the source's `MAX(LENGTH(col))` and move larger values to S3 — see [limits](../limits-and-error-codes.md) |

> **BYTEA cannot be a key.** DSQL rejects `bytea` (including from `BIT(n)`) in a primary key,
> UNIQUE constraint or index: `0A000: datatype bytea is not supported in a key`. Use BYTEA only for
> non-key columns. Map a `BINARY(16)` UUID key to `UUID`: export with `HEX(col)` and convert with
> `hex_col::uuid`. If the source stored `UUID_TO_BIN(u, 1)`, export with `BIN_TO_UUID(col, 1)`
> instead, because `HEX()` returns the swapped byte order. Map other keyed binary columns to hex
> `TEXT`; a key holds about 1,981 bytes, so about 990 bytes of binary.

### Other Types

Confirm the supported types and operators via the AWS MCP Server's `aws___search_documentation` if
available, or the [DSQL supported data types](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-data-types.html).

| MySQL Type     | DSQL Equivalent                                           | Notes                                                                                            |
| -------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| JSON           | JSON (default); MAY upgrade to JSONB                      | Keep as `JSON`; MAY upgrade to `JSONB` when querying with `@>`/`?`                                     |
| AUTO_INCREMENT | UUID with gen_random_uuid(), IDENTITY column, or SEQUENCE | See [AUTO_INCREMENT Migration](ddl-auto-increment.md#auto_increment-migration) for all three options |

---

## MySQL Features Requiring DSQL Alternatives

MUST use the following DSQL alternatives for these MySQL features:

| MySQL Feature                      | DSQL Alternative                                    |
| ---------------------------------- | --------------------------------------------------- |
| FULLTEXT indexes                   | Application-layer text search                       |
| SPATIAL indexes                    | Application-layer spatial queries                   |
| ENGINE=InnoDB/MyISAM               | MUST omit (DSQL manages storage automatically)      |
| ON UPDATE CURRENT_TIMESTAMP        | Application-layer timestamp management              |
| GENERATED columns (virtual/stored) | `GENERATED ALWAYS AS (expr) STORED` in `CREATE TABLE` only (rejected in `ADD COLUMN`); otherwise application-layer computation |
| PARTITION BY                       | MUST omit (DSQL manages distribution automatically) |
| TRIGGERS                           | Application-layer logic                             |
| STORED PROCEDURES                  | Application-layer logic                             |
| STORED FUNCTIONS                   | `CREATE FUNCTION ... LANGUAGE sql` for a plain-SQL body; otherwise application-layer logic |

---

## MySQL DDL Operation Mapping

### Directly Supported Operations

These MySQL operations have direct DSQL equivalents:

| MySQL DDL                                  | DSQL Equivalent                                     |
| ------------------------------------------ | --------------------------------------------------- |
| `CREATE TABLE ...`                         | `CREATE TABLE ...` (with type adjustments)          |
| `DROP TABLE table_name`                    | `DROP TABLE table_name`                             |
| `ALTER TABLE ... ADD COLUMN col type`      | `ALTER TABLE ... ADD COLUMN col type` — MUST omit any DEFAULT or NOT NULL from the definition |
| `ALTER TABLE ... DROP COLUMN col`          | `ALTER TABLE ... DROP COLUMN col` — not for a primary key column |
| `ALTER TABLE ... ALTER COLUMN col SET DEFAULT val` | `ALTER TABLE ... ALTER COLUMN col SET DEFAULT val` — new rows only |
| `ALTER TABLE ... ALTER COLUMN col DROP DEFAULT` | `ALTER TABLE ... ALTER COLUMN col DROP DEFAULT`  |
| `ALTER TABLE ... MODIFY COLUMN col type NULL` | `ALTER TABLE ... ALTER COLUMN col DROP NOT NULL`   |
| `ALTER TABLE ... ADD CONSTRAINT ... CHECK` | `ADD CONSTRAINT ... CHECK (...) NOT VALID`, then `ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` |
| `ALTER TABLE ... ADD CONSTRAINT ... UNIQUE` | `CREATE UNIQUE INDEX ASYNC`, then `ADD CONSTRAINT ... UNIQUE USING INDEX` |
| `ALTER TABLE ... DROP CONSTRAINT name`     | `ALTER TABLE ... DROP CONSTRAINT name` — not for a primary key |
| `ALTER TABLE ... DROP INDEX name`          | `DROP INDEX name`; `ALTER TABLE ... DROP CONSTRAINT name` if the index backs a UNIQUE constraint |
| `ALTER TABLE ... DROP CHECK name`          | `ALTER TABLE ... DROP CONSTRAINT name`              |
| `ALTER TABLE ... RENAME COLUMN old TO new` | `ALTER TABLE ... RENAME COLUMN old TO new`          |
| `ALTER TABLE ... RENAME TO new_name`       | `ALTER TABLE ... RENAME TO new_name`                |
| `CREATE INDEX idx ON t(col)`               | `CREATE INDEX ASYNC idx ON t(col)` (MUST use ASYNC) |
| `DROP INDEX idx ON t`                      | `DROP INDEX idx` (MUST omit the ON clause)          |

See [constraint-operations.md](../ddl-migrations/constraint-operations.md) for the constraint
patterns and [column-operations.md](../ddl-migrations/column-operations.md) for the column ones.

### Operations Requiring Table Recreation Pattern

These MySQL operations MUST use the **Table Recreation Pattern** in DSQL:

| MySQL DDL                                                      | DSQL Approach                                                 |
| -------------------------------------------------------------- | ------------------------------------------------------------- |
| `ALTER TABLE ... MODIFY COLUMN col new_type`                   | Table recreation with type cast                               |
| `ALTER TABLE ... CHANGE COLUMN old new new_type`               | Table recreation (type change) or RENAME COLUMN (rename only) |
| `ALTER TABLE ... ALTER COLUMN col datatype`                    | Table recreation with type cast                               |
| `ALTER TABLE ... MODIFY COLUMN col type NOT NULL`              | Table recreation with NOT NULL in new definition              |
| `ALTER TABLE ... ADD PRIMARY KEY (cols)`                       | Table recreation with the PK, uniqueness validated first      |
| `ALTER TABLE ... DROP CONSTRAINT <pk_name>`                    | Table recreation without the primary key                      |
| `ALTER TABLE ... DROP PRIMARY KEY, ADD PRIMARY KEY (new_cols)` | Table recreation with new PK                                  |

### Operations Requiring Application-Layer Implementation

MUST implement these MySQL operations at the application layer:

| MySQL DDL                              | DSQL Approach                                             |
| -------------------------------------- | --------------------------------------------------------- |
| `ALTER TABLE ... ADD FULLTEXT INDEX`   | MUST implement text search in application layer           |
| `ALTER TABLE ... ADD SPATIAL INDEX`    | MUST implement spatial queries in application layer       |
| `ALTER TABLE ... ENGINE=...`           | MUST omit                                                 |
| `ALTER TABLE ... AUTO_INCREMENT=...`   | Use SEQUENCE with setval() or IDENTITY column; other sessions keep handing out their cached values, so MUST NOT `setval` below the sequence's `last_value` |
| `CREATE TRIGGER`                       | MUST implement in application-layer logic                 |
| `CREATE PROCEDURE`                     | MUST implement in application-layer logic                 |
| `CREATE FUNCTION`                      | Convert if the body is plain SQL; procedural control flow must move to the application layer |

### Functions

DSQL supports SQL-language functions only — see
[CREATE FUNCTION → LANGUAGE sql Only](../pg-migrations/schema-objects.md#create-function--language-sql-only)
for the supported body forms and the rejected languages. Confirm current support via the AWS MCP
Server's `aws___search_documentation` if available (`aurora dsql unsupported features`), or the
[unsupported features list](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html).

### Foreign Keys

MUST preserve the relationship rather than moving it to the application layer — see
[Foreign Key Constraints](../foreign-keys.md).

| MySQL DDL                          | DSQL Approach                                                     |
| ---------------------------------- | ----------------------------------------------------------------- |
| `CREATE TABLE ... FOREIGN KEY ...` | Preserve the foreign key constraint                               |
| `ALTER TABLE ... ADD FOREIGN KEY`  | Add `NOT VALID`, then `ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` |
| `ALTER TABLE ... DROP FOREIGN KEY` | `ALTER TABLE ... DROP CONSTRAINT`                                 |

---

## MySQL-to-DSQL Type Conversion Validation Matrix

| MySQL From Type               | DSQL To Type       | Validation                                              |
| ----------------------------- | ------------------ | ------------------------------------------------------- |
| VARCHAR -> INT/INTEGER        | VARCHAR -> INTEGER | MUST validate all values are numeric                    |
| VARCHAR -> TINYINT(1)/BOOLEAN | VARCHAR -> BOOLEAN | MUST validate values are 'true'/'false'/'t'/'f'/'1'/'0' |
| INT/INTEGER -> VARCHAR        | INTEGER -> VARCHAR | Safe conversion                                         |
| TEXT -> VARCHAR(n)            | TEXT -> VARCHAR(n) | MUST validate max length <= n                           |
| DATETIME -> DATE              | TIMESTAMP -> DATE  | Safe (truncates time)                                   |
| INT -> DECIMAL                | INTEGER -> DECIMAL | Safe conversion                                         |
| ENUM -> VARCHAR               | VARCHAR -> VARCHAR | Safe (already stored as VARCHAR in DSQL)                |
| MEDIUMINT -> BIGINT           | INTEGER -> BIGINT  | Safe conversion                                         |
| FLOAT -> DECIMAL              | REAL -> DECIMAL    | May lose precision; MUST validate acceptable            |
