# Grants: a New Table Is Not Exposed Until You GRANT It

A new table's migration grants it to `anon` and/or `authenticated` (no grant: `42501`) and adds a policy per operation (no policy: a read returns `[]`, an insert fails `409 WRITE_CONFLICT`). In policies, wrap `auth.uid()` as `(select auth.uid())`; give UPDATE a SELECT policy and `WITH CHECK`, create views `security_invoker`; never fix access to users' data by disabling RLS, `USING (true)` or `SECURITY DEFINER`.

The Data API reaches a table only after the migration grants it to `anon` and/or `authenticated`. RLS then decides which rows each role sees. Without a grant, a call answers `{"code":"42501","message":"permission denied for table <t>"}`, and the `hint` names the missing privilege. That can be intended (a signed-out read of a private table); grant only the role that should reach it. The status depends on the caller: `401` with only the publishable key (`anon`), `403` when signed in (a Bearer JWT, `authenticated`). A `401` or `403` with code `42501` is a missing grant, not a bad key or token. Write the grants in the same migration as the table:

```sql
grant select on public.notes to authenticated;                       -- add anon only if signed-out users may read
grant insert, update, delete on public.notes to authenticated;        -- only the operations your policies allow
```

- Use `bigint generated always as identity` keys (or `uuid default gen_random_uuid()`). A write with a taken key fails even when RLS hides the row, so an insert can probe whether a row it can't read holds a key it can name. Neither of these gives a caller another user's key to try: an insert can't set a `generated always` key at all, and nobody can guess a random uuid. For any other key, replace the table-level `insert, update` above with grants on the other columns, `grant insert (body), update (body) on public.notes to authenticated;` (`delete` stays as it is): a table-level grant covers the key column too. A `serial` key also needs `grant usage on sequence public.<t>_id_seq to authenticated;` (and `anon` if anon inserts), or every insert fails with `permission denied for sequence`.
- Grant only what a policy covers. The grant says which roles may try an operation; the policy says which rows they get.
- The local stack matches the cloud: no default grants to `anon` or `authenticated`, and RLS on for every new table in `public`, so a table that works locally works deployed. Write its grant and its policies in its migration.

## Row level security

In the cloud, RLS is **enabled automatically on every new table**, and on the local stack too ([Grants](#grants-a-new-table-is-not-exposed-until-you-grant-it)). Still write `alter table ... enable row level security` in the migration. A table with RLS on and no policies lets `anon` and `authenticated` change nothing: a read is an empty list, not an error, an update or delete affects 0 rows, and an insert fails with `409` `WRITE_CONFLICT`, whose answer does not name the cause (the database log does: [troubleshooting](backend-troubleshooting-data.md)). `local db query`, as `amplify_admin`, which bypasses RLS, still shows the rows.

Checklist for every table (write it in the same migration as the table):

- **Grant the table** to the roles that use it ([Grants](#grants-a-new-table-is-not-exposed-until-you-grant-it)); RLS filters only what a grant lets through.
- **One policy per operation, `TO` a role, with an ownership predicate.** `TO authenticated` alone authenticates without authorizing — every signed-in user gets every row.
- **UPDATE needs a SELECT policy too.** An UPDATE only touches rows the caller can SELECT; without one it silently affects 0 rows.
- **Write UPDATE with both `USING` and `WITH CHECK`.** Without `WITH CHECK`, PostgreSQL checks the new row against `USING`, so a `USING` that does not pin the owner lets a user move a row to another owner; spelling out both keeps the rule for new values explicit.
- **In policies, wrap `auth.uid()` as `(select auth.uid())`** so it is evaluated once per statement, and index the owner column. Column defaults take plain `default auth.uid()`: Postgres rejects a subquery in a `DEFAULT` (`cannot use subquery in DEFAULT expression`).
- **Create every view `with (security_invoker = true)`** so the caller's policies apply. A view with `security_invoker = false`, set at create or by `alter view`, runs as its owner and bypasses RLS; a new view that omits the option is made `security_invoker`, on the local stack and a deployed backend alike.
- **`SECURITY DEFINER` functions bypass RLS.** Never add it to silence `permission denied`; fix the grant or policy (`grant execute on function public.f(...) to authenticated;`). If a definer function is truly needed (members who see each other, public counts over private rows: [backend-auth-policies.md](backend-auth-policies.md)), create it in a schema of its own (`create schema private` in a migration), which `/rest/rpc` does not serve, and grant the role whose policy calls it `usage on schema private` and `execute` on the function. Wherever it lives, check `auth.uid()` in its body, return only what that caller may see, and give it `set search_path = ''` with every name schema-qualified (`db lint --schema public,private` warns `function_search_path_mutable` otherwise; a plain `db lint` checks only `public`). In `public`, any role you grant `execute` can also call it at `/rest/rpc/<name>` (a new function has none for `anon` or `authenticated`), so grant it only to the role that needs it.
- **Never "fix" access by disabling RLS or using `USING (true)`** on data that belongs to users — that exposes every row through the Data API.
- **No write access for `anon`** unless the feature is explicitly public.
- **Audit it with `aws amplifygen3 local db lint --level error`** (`db lint` for a deployed backend): it reports, as an error, a `public` table with row level security off that `anon` or `authenticated` can reach (`rls_disabled_in_public`), and `--fail-on error` makes it exit 255 (`lint_failed`) in CI ([backend-database-local.md](backend-database-local.md#commands)).
- **Test access as users through the Data API, not SQL:** `local db query` and `db query` log in as `amplify_admin`, which bypasses RLS and can't `set role` (`permission denied to set role`): [Testing policies](backend-auth-policies.md#testing-policies).
