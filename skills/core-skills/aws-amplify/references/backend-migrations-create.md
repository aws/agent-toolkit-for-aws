# Backend Migrations

`local migration create --description "..."`, write the table, its grants, RLS and policies into the file, then `local migration apply`. Never edit an applied file (`checksum_mismatch`); a new file sorts after every applied one; an owner column is `text` and may reference `auth."user"(id)`; `deploy` applies destructive SQL without asking. A table only its owner reads and writes needs nothing beyond this file: [the template](#a-migration-template) has its grant, RLS and policies. Other access patterns and testing access as users are in [backend-auth-policies.md](backend-auth-policies.md); the grant and RLS rules and their failure modes are in [backend-auth-grants-rls.md](backend-auth-grants-rls.md).

The schema is the ordered set of SQL files in `migrations/`. They are the only SQL any command applies: `local migration apply` applies them to the local stack, and `deploy` applies them to the environment's backend.

## Rules

1. **Migrations only.** SQL in `schema/` is ignored; nothing reads that folder.
2. **File names:** `<14-digit UTC timestamp>_<description>.sql`, e.g. `20260624235000_add_orders.sql`. Any other `*.sql` in `migrations/` makes `apply`, `list` and `reset` fail with `naming_error`, and `local run` with `migration_failed`. Let `local migration create` name them. A new file must sort after every file already applied: a cloud `deploy` refuses one that sorts before an applied file (`MIGRATION_FAILED`, `migration '<id>' is out of order`) and applies nothing. `local migration apply` refuses it the same way, but checks only the files the local database applied, so it misses a file that sorts before one only the environment applied. Rename it to a later timestamp before deploying, and only while no environment has applied it: one that applied it under the old name refuses the next deploy (`already-applied migration '<id>' is missing from the submitted stack`).
3. **Never edit an applied migration.** Each applied file is recorded by name and sha256 checksum in `amplify.migrations`. Editing it makes the next `apply` refuse with `checksum_mismatch` and apply nothing. Revert the edit and write a new migration. `local run` and `apply` apply every pending file, a new empty one too, so write the SQL before either runs.
4. **Applied in filename order, each file in one transaction.** If a statement fails, the file is not recorded and rolls back, except what a `COMMIT` in it committed: that stays, and the next `apply` or `deploy` reruns it. Split the file rather than write `COMMIT`. Earlier files stay applied and later ones are not attempted, so fix the file and run `apply` (or `deploy`) again.
5. **There are no down migrations.** To undo a change, write a new migration that reverses it. Once it has been deployed, the cloud database has it too.
6. **`deploy` applies destructive SQL without asking.** `drop table`, `drop column`, `truncate` or a column type change in a migration deletes or rewrites that data in the environment you deploy to, production included, with no warning. Tell the user what data it removes and get their go-ahead before deploying it, `production` above all.
7. **A cloud table has rows; a fresh local one may not.** `add column ... not null` (or `set not null`) with no `default` passes on an empty local table and fails the deploy with `23502` (`contains null values`) on a table with rows. Add the column with a constant `default` (not `default auth.uid()`: no user is signed in while a migration runs, so it is null), or add it nullable, `update` the existing rows, then `set not null`, in the same migration. Don't delete the existing rows to get it through unless the user says they are disposable.
8. **Tables the app calls go in `public`** (unqualified names land there): only `public` is served by the Data API. A migration may `create schema` of its own, such as `private` for a function the Data API must not serve; the platform's schema names are refused, `amplify`, `auth`, `extensions`, `storage` and `realtime` among them: a migration that creates one fails. `amplify` and `auth` are platform schemas — do not create or alter objects in them.
9. Every new table needs `enable row level security` and its policies in the same migration; [the template](#a-migration-template) shows them.
10. **An owner column is `text`** with `default auth.uid()`, plus an index on it. It may reference the user: `owner_id text not null default auth.uid() references auth."user"(id) on delete cascade` deletes the user's rows with the user. A `uuid` column can't match the user's `text` id (`Key columns "owner_id" and "id" are of incompatible types: uuid and text`). Nothing in `auth` can be created or altered: a trigger on `auth."user"` fails with `permission denied for table user`.
11. **`create or replace function` replaces the function's settings.** A `set` it leaves out (a `statement_timeout`, a `search_path`) is gone after it runs. Read them first with `local db query` (or `db query` on a deployed backend): `select proconfig from pg_proc where oid = 'public.f(text)'::regprocedure`, and carry each into the new definition.
12. **A change made outside migrations** (a `db query` on one environment) is fixed with a new migration, never by editing an applied one: [debugging.md](debugging-database-log.md#database-log).

## Create and apply

```bash
aws amplifygen3 local migration create --description "add orders table"
# → migrations/20260923035435_add_orders_table.sql, containing only "-- add orders table"
#   write the SQL into it, then:
aws amplifygen3 local migration apply
```

- `--description` is **required** and is a flag, not a positional. It is slugified into the file name.
- `apply` needs the local stack running (`local run`); otherwise `not_running` / `connection_error`.
- Success: `{"ok": true, "data": {"applied": 1, "skipped": 3, "total": 4, "not_in_folder": []}, "next_steps": [...]}` (`not_in_folder`: applied ids no file in `migrations/` names). Nothing pending → "All N migrations already applied".

One-liner that still creates a tracked file:

```bash
aws amplifygen3 local migration apply --sql "create index orders_user_idx on public.orders (user_id)" --migration-name "index orders by user"
```

`--migration-name` is required with `--sql`. The CLI writes `migrations/<timestamp>_index_orders_by_user.sql` with exactly that SQL, then applies all pending files.

## A migration template

```sql
-- migrations/20260923040000_create_notes.sql
create table public.notes (
  id         bigint generated always as identity primary key,
  owner_id   text not null default auth.uid(),      -- auth.uid() returns text
  body       text not null,
  created_at timestamptz not null default now()
);

create index notes_owner_idx on public.notes (owner_id);

-- New tables get RLS automatically; state it anyway, so the migration doesn't depend on that default.
alter table public.notes enable row level security;

create policy "notes_select_own" on public.notes for select
  to authenticated using ((select auth.uid()) = owner_id);
create policy "notes_insert_own" on public.notes for insert
  to authenticated with check ((select auth.uid()) = owner_id);
create policy "notes_update_own" on public.notes for update
  to authenticated using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);
create policy "notes_delete_own" on public.notes for delete
  to authenticated using ((select auth.uid()) = owner_id);

-- The Data API reaches a table only after a grant; RLS then filters rows.
grant select, insert, update, delete on public.notes to authenticated;
```
