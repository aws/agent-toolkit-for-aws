# Policy Patterns

Owner-only, public-read and admin-table policies, and how to test them as two users and signed out through the Data API: SQL (`local db query`, `db query`) bypasses RLS and can't stand in for a user. Delete each test row by its key, never with an unscoped `delete`, and each test user when you are done. The patterns already apply the grant and RLS rules; the rules, their failure modes and `db lint`, which finds a table with RLS off, are in [backend-auth-grants-rls.md](backend-auth-grants-rls.md).

Owner-only (the default for user data) is written out in the template in [backend-migrations-create.md](backend-migrations-create.md#a-migration-template): one policy per operation, each `to authenticated` with `(select auth.uid()) = owner_id` as its `using` (select, update, delete) and its `with check` (insert, update), plus `grant select, insert, update, delete` to `authenticated`.

Public read, owner write (owners also see their own private rows):

```sql
create policy "read_public_or_own" on public.routines for select to anon, authenticated
  using (is_public or owner_id = (select auth.uid()));
create policy "owner_insert" on public.routines for insert to authenticated with check ((select auth.uid()) = owner_id);
create policy "owner_update" on public.routines for update to authenticated
  using ((select auth.uid()) = owner_id) with check ((select auth.uid()) = owner_id);
create policy "owner_delete" on public.routines for delete to authenticated using ((select auth.uid()) = owner_id);
grant select on public.routines to anon, authenticated;
grant insert, update, delete on public.routines to authenticated;
```

Admins or team members, from a table (never from a token claim: the user's JWT carries only fixed claims, listed in [backend-auth-keys.md](backend-auth-keys.md)):

```sql
create table public.admins (user_id text primary key);
alter table public.admins enable row level security;
create policy "admins_see_self" on public.admins for select to authenticated using (user_id = (select auth.uid()));
grant select on public.admins to authenticated;

create policy "own_or_admin_select" on public.orders for select to authenticated using (
  owner_id = (select auth.uid())
  or exists (select 1 from public.admins a where a.user_id = (select auth.uid()))
);
```

To make someone an admin on a deployed environment, look their id up by email and insert it. In `production`, get the user's go-ahead before the insert. They must have signed up first: a migration can't do it, since it runs in every environment, and where that user hasn't signed up its lookup by email inserts nothing, with no error. `db query` runs as the role that owns the tables your migrations create, so RLS does not block the insert (on a table with `force row level security`, only where `amplify_admin` is `BYPASSRLS`):

```bash
u=$(aws amplifygen3 backend user get --env production --email rosie@example.com --output json)
[ "$(jq -r .EmailVerified <<<"$u")" = true ] || { echo "email not verified" >&2; exit 1; }  # else whoever signed up with it gets admin
id=$(jq -r .Id <<<"$u")
aws amplifygen3 db query "insert into public.admins (user_id) values ('$id')" --env production
```

Removing an admin is a `delete from public.admins where user_id = '...'`, with the same go-ahead in `production`. On the local stack, the same two steps use `local backend user get` and `local db query`.

Members who see each other (a shared list, a team): a policy on `list_members` that reads `list_members` fails with `infinite recursion detected in policy` (`42P17`). Read the caller's memberships through a `SECURITY DEFINER` helper in a schema of its own, which `/rest/rpc` does not serve:

```sql
create schema private;
create function private.my_list_ids() returns setof bigint language sql stable security definer set search_path = ''
  as $$ select list_id from public.list_members where user_id = (select auth.uid()) $$;
grant usage on schema private to authenticated;
grant execute on function private.my_list_ids() to authenticated;
create policy "members_see_members" on public.list_members for select to authenticated
  using (list_id in (select private.my_list_ids()));
```

Public counts or availability over private rows (taken slots, vote totals): keep the private table's policies owner-only, never `using (true)`, and return only what may be public from a definer function in `public`, called with `backend.rpc('taken_slots')`:

```sql
create function public.taken_slots() returns table (slot_id bigint) language sql stable security definer set search_path = ''
  as $$ select slot_id from public.bookings $$;
revoke execute on function public.taken_slots() from public, anon;
grant execute on function public.taken_slots() to authenticated;   -- and anon only if signed-out visitors may see it
```

A policy that lets `anon` or `authenticated` read a row hands out every granted column of it through the Data API, whatever the page shows: say which columns when you tell the user who can see what.

A view that respects the caller's policies:

```sql
create view public.order_summaries with (security_invoker = true) as
  select o.id, o.total, c.name from public.orders o join public.customers c on c.id = o.customer_id;
```

## Testing policies

Test every policy change as the owner, as a second user, and signed out, through the Data API. SQL can't stand in for a user: every `local db` command, like a deployed backend's `db` commands, logs in as `amplify_admin`, which bypasses RLS and can't switch to `authenticated` or `anon` (`permission denied to set role`). The same calls test the local stack (`local.endpoint` and `hpk_v1.local`) and a deployed backend (`preview`'s `AMPLIFY_BACKEND_URL` and the publishable key its deployment injected, both read with `deployment get -e preview --query` ([Calling a deployed backend](backend-endpoint.md#calling-a-deployed-backend))):

1. Sign up users A and B (`POST /auth/sign-up/email` with `{"email", "password", "name"}`) and get each a JWT: `POST /auth/sign-in/email` sets the session cookie, and `GET /auth/token` with it returns `token`. Every call sends the publishable key as `apikey`; a call as a user adds `Authorization: Bearer <jwt>` ([Calling the Data API](backend-auth-data-api.md) has the curl).
2. A inserts a row with `Prefer: return=representation` (`201`). It persists, so delete it when you're done: as A with `DELETE /rest/notes?id=eq.<id>` and `Prefer: return=representation`, which returns the deleted row (`[]` means no policy let A delete it), or by its `id` with `local db query` / `db query`. Do the same for any row a failed check created.
3. B reads and updates A's row (`[]`), and inserting with A's `owner_id` fails: `42501` `new row violates row-level security policy`, which the backend, deployed or local, answers as `409` `WRITE_CONFLICT`, with the `42501` on a `database` line from the same moment. A's update that moves its own row to B's `owner_id` fails the UPDATE policy's `WITH CHECK` the same way (`409` `WRITE_CONFLICT`), so a `curl -f` check stops there.
4. A signed-out read (the publishable key alone) returns only public rows, or `42501` when `anon` has no grant.
5. Delete each test user you created, by email, and name them in your answer: `aws amplifygen3 local backend user delete --email <email> --yes` (deployed: `aws amplifygen3 backend user delete --env preview --email <email> --yes`). The go-ahead for the test users covers it ([backend-auth-users.md](backend-auth-users.md)).

- The tables hold the app's real data. Never clean up with an unscoped `delete from <table>` or `truncate`: delete each test row by its key.
- Confirm RLS is on: `aws amplifygen3 local db query "select relname, relrowsecurity from pg_class where relnamespace = 'public'::regnamespace and relkind = 'r'"`.
- A check script in JavaScript or TypeScript uses the SDK, one client per user ([backend-sdk-client.md](backend-sdk-client.md), [backend-sdk-auth.md](backend-sdk-auth.md)).
