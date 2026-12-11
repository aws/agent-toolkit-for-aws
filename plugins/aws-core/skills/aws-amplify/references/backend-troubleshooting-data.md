# Backend Troubleshooting: Empty Results and Permission Denied

`[]` while `db query` shows rows is a missing SELECT policy, `42501` a missing grant, which can be intended (`401` signed out, `403` signed in), and an UPDATE that changes nothing a missing SELECT policy. Fix it in a new migration; never disable RLS or add `SECURITY DEFINER` to get past it (a definer helper for shared rows or public counts: [backend-auth-policies.md](backend-auth-policies.md)).

On a deployed backend, read the failing call's backend access line (`error_reason`, `auth_role`, `rows_returned`) and the database log's `ERROR` line before the code: `aws amplifygen3 logs get --log-type access -e production --filter '{ $.surface = "backend" && $.status_code >= 400 }'`, then `logs get --log-type database -e production --filter '{ $.error_severity = "ERROR" }'` ([debugging.md](debugging-access-log.md#access-log-backend-lines)).

To read the live schema, policies and grants, or a write's effect, query the database: `aws amplifygen3 db query --env production "<sql>"` (`aws amplifygen3 local db query "<sql>"` locally). The SQL is positional, or `--file <path>`: `db query` has no `--sql` flag. It logs in as `amplify_admin`, which bypasses RLS, and a write is real: in `production`, only with the user's go-ahead ([backend-database-cloud.md](backend-database-cloud.md)).

## Symptoms

**API returns `[]` but `db query` shows rows.** No SELECT policy matches the caller's role, so RLS filters every row; `local db query` and the deployed backend's `db query` log in as the admin role `amplify_admin`, which owns the tables and bypasses RLS. Add the policy in a new migration ([Row level security](backend-auth-grants-rls.md#row-level-security)); disabling RLS or using a key that bypasses it would expose every row.

**UPDATE/DELETE returns success but nothing changes.** An UPDATE only touches rows the caller can SELECT, so with no SELECT policy it silently affects 0 rows. Add both, in a new migration:

```sql
create policy "tasks_select_own" on public.tasks for select to authenticated
  using ((select auth.uid()) = owner_id);
drop policy if exists "tasks_update_own" on public.tasks;
create policy "tasks_update_own" on public.tasks for update to authenticated
  using ((select auth.uid()) = owner_id) with check ((select auth.uid()) = owner_id);
```

Send `Prefer: return=representation` so an empty result exposes a 0-row update.

**Every signed-in user sees everyone's rows.** A policy is `TO authenticated using (true)` or has no ownership predicate, a view has `security_invoker = false` (it runs as its owner), or server code uses a `service_role` client (one that SigV4-signs its requests) for user requests.

**`permission denied for table <t>` (`42501`).** `401` signed out, `403` signed in. The table has no grant for the caller's role. That can be intended: a signed-out read of a private table should fail. The error's `hint` names the missing privilege; don't add a grant just because it does. Check the table's policies, grant only the role that should reach it (never `anon` on private data) in a new migration, then `local migration apply` or `deploy`. See [backend-auth-grants-rls.md](backend-auth-grants-rls.md).

**`WRITE_CONFLICT` (`409`) on an insert, update, upsert or delete.** The database refused the write: a unique key already taken (possibly by a row the caller can't see), a foreign key with no matching row or rows still referencing the deleted one, an exclusion constraint, an INSERT/UPDATE policy's `WITH CHECK` the new row fails (an owner column set to someone else, or not set), or no INSERT policy at all. The answer doesn't say which on purpose. Read the cause in the database log: `local logs --log-type database` locally, `logs get --log-type database -e <env>` deployed. In the app, say something like "couldn't save: that may already exist" rather than naming one cause.

**`permission denied for function`.** Grant `execute` to `authenticated`; do not make the function `SECURITY DEFINER` to hide the error: a definer function bypasses RLS ([backend-auth-grants-rls.md](backend-auth-grants-rls.md#row-level-security)).

**`operator does not exist: uuid = text` in a policy.** `auth.uid()` is `text`; make the owner column `text` or cast.

**Tables in `schema/` never appear.** Nothing reads `schema/`; move the SQL into a migration.
