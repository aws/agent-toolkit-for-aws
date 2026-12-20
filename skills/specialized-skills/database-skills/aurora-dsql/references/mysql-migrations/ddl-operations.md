# MySQL to DSQL Migration: DDL Operations

Migration patterns for specific MySQL DDL operations to DSQL-compatible equivalents.

**MUST read [type-mapping.md](type-mapping.md) first** for data type mappings and the CRITICAL Destructive Operations Warning.
**MUST read [ddl-migrations/overview.md](../ddl-migrations/overview.md)** for the general Table Recreation Pattern and user verification requirements.

---

## Table Recreation Pattern Overview

**MUST** follow the canonical
[Table Recreation Pattern](../ddl-migrations/overview.md#table-recreation-pattern-overview),
including the foreign-key and view dependency check, write fencing, and user verification at each
step.

### Transaction Rules

- **MUST batch** migrations exceeding 3,000 row mutations
- **PREFER batches of 500-1,000 rows** for optimal throughput
- **MUST respect** 10 MiB data size per transaction
- **MUST respect** 5-minute transaction duration

---

## Common Verify & Swap Pattern

All migrations below end with the canonical
[Common Verify & Swap Pattern](../ddl-migrations/overview.md#common-verify--swap-pattern): stop
writes, compare row counts and primary-key sets, obtain explicit user confirmation before
`DROP TABLE`, and wait for rebuilt indexes before resuming writes.

---

## Detailed Migration Patterns

Load the relevant file for the specific MySQL DDL operation you need to migrate:

- **[ddl-column-changes.md](ddl-column-changes.md)** — ALTER COLUMN type, DROP COLUMN
- **[ddl-auto-increment.md](ddl-auto-increment.md)** — AUTO_INCREMENT to UUID/IDENTITY/SEQUENCE
- **[ddl-type-alternatives.md](ddl-type-alternatives.md)** — ENUM, SET, ON UPDATE CURRENT_TIMESTAMP, FOREIGN KEY
- **[ddl-constraints.md](ddl-constraints.md)** — SET/DROP NOT NULL, SET/DROP DEFAULT
- **[ddl-structural.md](ddl-structural.md)** — ADD/DROP CONSTRAINT, MODIFY PRIMARY KEY
- **[ddl-batching.md](ddl-batching.md)** — Batched migration pattern, error handling and recovery
