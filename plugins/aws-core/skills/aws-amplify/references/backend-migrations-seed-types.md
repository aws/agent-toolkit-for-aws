# Seed Data

Sample data goes in `seed.sql` (`local backend seed`; `deploy` never runs it), written to tolerate re-runs. `local reset --yes` wipes the local data and replays every migration: get the user's go-ahead first, and an answer that gives the command says before it that it deletes the local data and that the user confirms first. Types: `local gen-types --output-file <the file the app imports>`, never `>` a file and never `--out`.

Sample data belongs in a seed file, not a migration. A migration is recorded by name and checksum and can't be edited once applied; a seed is not recorded at all, so you can change it and re-run it.

```bash
aws amplifygen3 local backend seed                     # runs ./seed.sql
aws amplifygen3 local backend seed --file seeds/demo.sql
```

- Missing file → `seed_not_found`. Empty file → "nothing to seed".
- Write seeds so they tolerate re-runs (`insert ... on conflict do nothing`).
- Seeds run with no signed-in user, so `auth.uid()` is null: set owner columns explicitly, or a `not null default auth.uid()` column rejects the row. Where an owner column references `auth."user"`, the id must be a real user's: create one first (`printf %s "$DEMO_PASSWORD" | aws amplifygen3 local backend user create --email demo@example.com`; on a deployed environment, `aws amplifygen3 backend user create --env <env>`, then `backend seed --env <env>`), then `insert into public.notes (owner_id, body) select id, 'hello' from auth."user" where email = 'demo@example.com' and not exists (select 1 from public.notes where body = 'hello')` (the `not exists` keeps a re-run from adding it again). `local reset` deletes the local users, so `local reset --seed` inserts none of these rows: with the user's go-ahead run `local reset --yes`, recreate the user, then `local backend seed`.
- `deploy` never runs `seed.sql`; reference data a deployed app needs belongs in a migration.

## Reset the local database

```bash
aws amplifygen3 local reset                    # without --yes (stdout not a terminal, or CI=true): changes nothing, exits 252
aws amplifygen3 local reset --yes              # once the user agrees
aws amplifygen3 local reset --seed --yes       # ...then run ./seed.sql
```

- **Destructive:** it drops every object in `public` (tables, views, functions, types), deletes the sign-in users with their sessions, clears the migration record and the captured Mailpit mail, then re-applies every migration (and, with `--seed`, `./seed.sql`). Ask the user first. Without `--yes`, where it can't ask (stdout not a terminal, or `CI=true`, which the CLI sets in an agent session it recognizes unless `CI` is set), it changes nothing and fails `confirmation_required` (exit 252); at a terminal it asks y/N, and a no changes nothing and exits 0.
- Needs the stack running: otherwise it fails `not_running` (exit 253) before asking.
- It is the local escape hatch after an edited migration or a messy experiment. It never touches the cloud.

## Generate TypeScript types

```bash
# --output-file takes the file the app already imports its types from; regenerate that one
aws amplifygen3 local gen-types --output-file src/db.types.ts
```

- Introspects the **running local stack** (`not_running` otherwise). TypeScript is the only `--language`.
- **Write over the file the app already imports.** In an existing project take the path from its imports, not from this example (`grep -rn "\.types" src/`), and pass that to `--output-file`: without it the types go to `types.ts` in the current directory, and a new file beside the old one leaves the app on the stale types and `tsc --noEmit` fails.
- **It writes the file itself; do not redirect it.** The file is replaced, never appended to, and starts with `// This file was auto-generated. Do not edit.`. Stdout carries only the result (`{"ok": true, "data": {"file": "types.ts", "schemas": "public", "bytes": <n>}, ...}` when it is not a terminal), so `> file` writes that JSON, not types.
- The flag is `--output-file`, not `--out`: the aws CLI reads `--out` as its global `--output` and fails with exit 252 `argument --output: Found invalid choice`.
- `--schema public,app` picks schemas (comma-separated, default `public`); `--default-schema` must be one of them.
- Regenerate after every migration.
- **A function's `returns table (...)` columns are typed non-null**, even when the column behind one is nullable: Postgres records no nullability for them, so `location text` comes out as `location: string`. A scalar return (`returns text`) is typed non-null the same way. When the function returns whole rows of one table, declare it `returns setof <table>`: its rows then take each column's nullability from the table. Otherwise widen the nullable columns in app code, not in the generated file, which the next `gen-types` overwrites:

  ```ts
  type EventRow = Omit<Database['public']['Functions']['find_events']['Returns'][number], 'location'> & { location: string | null }
  ```

- **For a deployed backend**, `aws amplifygen3 backend gen-types --output-file src/db.types.ts [--env <env>]` takes the same flags plus `--app`, `--deployment-id` and `--branch-arn`. It runs psql in a container from the local backend image when Docker or Finch is running, or the psql 16+ that `--psql` or `AWS_AMPLIFY_PSQL_BIN` names ([the client options](backend-database-cloud.md#the-postgresql-client)). It connects as the environment's database role, so objects that role cannot read are left out.
