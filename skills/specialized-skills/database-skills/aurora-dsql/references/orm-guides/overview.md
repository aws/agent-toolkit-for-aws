# ORM Migration Quick Reference

Adapter names and key gotchas per framework. This file provides DSQL-specific adapter
names and configuration not available in general documentation.

## Table of Contents

- [Adapters](#adapters)
- [SELECT FOR UPDATE](#select-for-update)
- [Key Gotchas Per Framework](#key-gotchas-per-framework)
- [Additional Resources](#additional-resources)

Before relying on generated foreign keys, **MUST** verify the selected adapter version's release
notes or inspect its generated DDL. When the adapter omits foreign key constraints, generate and lint
the DDL manually (see [dsql-lint.md](../dsql-lint.md)) to preserve the relationship.

Across adapters, inline foreign keys in `CREATE TABLE` use DSQL foreign-key syntax.
Post-creation foreign keys **MUST** use `ADD CONSTRAINT ... NOT VALID`, followed by
`ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` and terminal job verification.

For existing tables, emit that sequence through the framework's raw-SQL migration hook:
`RunSQL` (Django), `migrationBuilder.Sql` (EF Core), Flyway/Liquibase (Hibernate), `execute`
(Rails), or `op.execute` (Alembic/SQLAlchemy). For tenant-scoped composite FKs, use raw DDL in
Django and Rails; EF Core, Hibernate, and SQLAlchemy provide composite relationship mappings.

## Adapters

| Framework  | Adapter                                 | Install                                                      |
| ---------- | --------------------------------------- | ------------------------------------------------------------ |
| Django     | `aurora_dsql_django`                    | `pip install django aurora-dsql-django "aurora-dsql-python-connector[psycopg]"` |
| EF Core    | `Amazon.AuroraDsql.EntityFrameworkCore` | `dotnet add package Amazon.AuroraDsql.EntityFrameworkCore`   |
| Hibernate  | `aurora-dsql-hibernate-dialect`         | `software.amazon.dsql:aurora-dsql-hibernate-dialect` (Maven) |
| Rails      | Standard `pg` gem + `aws-sdk-dsql`      | `gem 'pg'` + `gem 'aws-sdk-dsql'`                            |
| SQLAlchemy | `aurora_dsql_sqlalchemy`                | `pip install aurora-dsql-sqlalchemy "aurora-dsql-python-connector[psycopg]"` |

The Django adapter and `create_dsql_engine` default `sslrootcert` to `system`, which fails with the
psycopg binary wheels; pass a CA file path as described in [language.md](../language.md) (Python).

## SELECT FOR UPDATE

Aurora DSQL does not require equality predicates on every primary-key column for
`SELECT ... FOR UPDATE`; non-key predicates and queries that join multiple tables are supported.
It does not take blocking row locks. Instead, rows targeted by the locking clause participate in
optimistic commit-time conflict checks. If a concurrent transaction changes a targeted row, the
transaction that loses the commit race fails with SQLSTATE `40001`; retry the whole transaction
with backoff. Keep external side effects outside the retried callback or make them idempotent.

The primary key of each row targeted by the locking clause counts toward the 10 MiB
transaction-size limit.

`FOR UPDATE` and `FOR KEY SHARE` are supported. `FOR NO KEY UPDATE` and `FOR SHARE` are not supported.

## Key Gotchas Per Framework

### Django

| Issue             | Fix                                                                                                                                       |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| ENGINE            | `'aurora_dsql_django'` (not `django.db.backends.postgresql`)                                                                              |
| CONN_MAX_AGE      | ≤ 1800 (DSQL timeout is 1 hour)                                                                                                           |
| Migrations        | Each DDL in its own migration; `RunSQL("CREATE INDEX ASYNC ...")`                                                                         |
| SELECT FOR UPDATE | `select_for_update()` supports non-key filters and joined querysets that use inner joins; retry the whole transaction on SQLSTATE `40001` |
| AutoField         | Replace with `UUIDField(primary_key=True, default=uuid.uuid4)`                                                                            |
| ForeignKey        | Keep `ForeignKey`; the DSQL backend creates database constraints for new tables                                                           |

### EF Core (.NET)

Check the adapter's [NuGet page](https://www.nuget.org/packages/Amazon.AuroraDsql.EntityFrameworkCore) for the current minimum .NET, EF Core, and `Amazon.AuroraDsql.Npgsql` versions.

| Issue          | Fix                                                                                                                                                                                                                                                                                                                                                              |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Setup          | `AddDsqlDataSource(host)` then `UseDsql(sp)` in `AddDbContext` (IAM auth via `Amazon.AuroraDsql.Npgsql`)                                                                                                                                                                                                                                                         |
| PKs            | `Guid` keys with a store-generated `gen_random_uuid()` default — leave `Id` unset on insert                                                                                                                                                                                                                                                                      |
| Auto-increment | `long` keys via `dsql.EnableIdentityColumns()` — `cacheSize: 1` for near-strict ordering, larger (default ≥ 65536) for throughput                                                                                                                                                                                                                                |
| OCC retry      | `UseDsql` registers the adapter's `DsqlExecutionStrategy` by default (unlike connector OCC retry, which is opt-in); it retries `SaveChangesAsync` on SQLSTATE `40001` in implicit transactions. Inside an explicit transaction it does NOT retry — use `ExecuteInTransactionAsync` and call `ChangeTracker.Clear()` first so retries don't replay stale entities |
| FK constraints | Keep relationships and generated foreign keys. Cascades count toward DSQL transaction limits                                                                                                                                                                                                                                                                     |
| Isolation      | Requested isolation levels are ignored; `SET TRANSACTION ISOLATION LEVEL`, `SAVEPOINT`, and `LOCK TABLE` are filtered at the ADO.NET layer                                                                                                                                                                                                                       |
| Migrations     | The adapter rewrites EF Core-generated DDL for DSQL with its bundled dsql-lint (e.g. `CREATE INDEX` → `CREATE INDEX ASYNC`) and makes each statement idempotent (`CREATE TABLE IF NOT EXISTS`) so failed migrations re-run safely                                                                                                                                |

### Hibernate

| Issue          | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Dialect        | Set `hibernate.dialect=software.amazon.dsql.hibernate.dialect.AuroraDSQLDialect` explicitly (from `aurora-dsql-hibernate-dialect`)                                                                                                                                                                                                                                                                                                                                                                                            |
| ID generation  | `@GeneratedValue(strategy = GenerationType.UUID)`                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| OCC retry      | Prefer the [DSQL JDBC Connector](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_program-with-jdbc-connector.html) and its opt-in OCC retry helper (`OCCTransactionRunner` or `OCCRetry.execute(...)`) for SQLSTATE 40001 — retry is not automatic. For manual retry, walk the exception's cause chain to the `SQLException` (Hibernate wraps it) and check `"40001".equals(e.getSQLState())`; retry the whole transaction in a new `EntityManager`/`Session` after rolling back and closing the failed one. |
| Locking        | `PESSIMISTIC_WRITE` supports non-key predicates and inner-joined queries; it adds commit-time OCC checks rather than blocking row locks                                                                                                                                                                                                                                                                                                                                                                                       |
| FK constraints | Keep normal relationship mappings; the DSQL dialect exports foreign key constraints                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| DDL generation | `hibernate.hbm2ddl.auto = none` — manage DDL manually                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

### Rails

| Issue      | Fix                                                                                                                                                                                  |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| adapter    | `postgresql` (standard pg gem)                                                                                                                                                       |
| Auth       | Custom connection handler generating IAM tokens via `aws-sdk-dsql`                                                                                                                   |
| Migrations | `disable_ddl_transaction!` in each migration                                                                                                                                         |
| PKs        | `id: :uuid` in `create_table`                                                                                                                                                        |
| FKs        | Use `add_foreign_key ..., validate: false`, then run `ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` and verify the job                                                                  |
| Locking    | Use `Relation#lock` for non-key filters and joins inside a transaction; use `lock!` or `with_lock` for individual persisted records; retry the whole transaction on SQLSTATE `40001` |

### SQLAlchemy

| Issue      | Fix                                                                                |
| ---------- | ---------------------------------------------------------------------------------- |
| ForeignKey | Keep `ForeignKey` and `ForeignKeyConstraint`; the dialect emits inline constraints |

## Additional Resources

- [Migrating from PostgreSQL to Aurora DSQL — framework and ORM compatibility](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-migration-guide.html#dsql-framework-compatibility)
