# Calling the Data API

Call `<endpoint>/rest/<table>` with the `apikey` and, signed in, the user's Bearer JWT; filters are PostgREST syntax. `PGRST205` is no such table, `42501` no grant, `[]` no policy on a read, `409 WRITE_CONFLICT` on an insert (an empty `PATCH`/`DELETE` result is not a success). `service_role` is a SigV4-signed request from server code only; in JavaScript or TypeScript app code, use the SDK.

The Data API is at `<endpoint>/rest/<table>` ([The backend endpoint](backend-endpoint.md)).

```bash
API=$(jq -r '.local.endpoint' amplify.local.json)        # e.g. http://localhost:3001
KEY=hpk_v1.local                                          # the local publishable key; in the cloud, AMPLIFY_BACKEND_PUBLISHABLE_KEY

# sign in as a test user, get a JWT, and use it right away (tokens are short-lived)
: "${TEST_PASSWORD:?set TEST_PASSWORD to the test user's password}"   # a throwaway test account, never a real user's
curl -s -c jar -X POST "$API/auth/sign-in/email" -H "apikey: $KEY" -H 'content-type: application/json' \
  -d "$(jq -n --arg p "$TEST_PASSWORD" '{email: "a@example.com", password: $p}')"
JWT=$(curl -s -b jar -H "apikey: $KEY" "$API/auth/token" | jq -r '.token')

curl -s "$API/rest/notes?select=id,body&order=created_at.desc&limit=20" -H "apikey: $KEY" -H "Authorization: Bearer $JWT"
curl -s -X POST "$API/rest/notes" -H "apikey: $KEY" -H "Authorization: Bearer $JWT" \
  -H 'content-type: application/json' -H 'Prefer: return=representation' -d '{"body":"hello"}'
curl -s -X PATCH "$API/rest/notes?id=eq.1" -H "apikey: $KEY" -H "Authorization: Bearer $JWT" \
  -H 'content-type: application/json' -H 'Prefer: return=representation' -d '{"body":"edited"}'
```

- Filters are PostgREST syntax: `col=eq.v`, `gt.`, `in.(a,b)`, `is.null`, `order=col.desc`, `limit=`/`offset=`, embedding `select=*,items(*)`, functions via `POST /rest/rpc/<fn>`.
- `Prefer: return=representation` returns the affected rows. An empty array from a `PATCH`/`DELETE` means the policy filtered every row ([backend-auth-grants-rls.md](backend-auth-grants-rls.md#row-level-security)) or the filter matched nothing; it is not a success.
- A read returns at most 1,000 rows, whatever `limit=` asks: page with `limit=`/`offset=` and an `order=`. A request body over 10 MiB on `/rest` (1 MiB on `/auth`) is refused with 413 `PAYLOAD_TOO_LARGE`.
- A table that is not in the schema returns `PGRST205`; a table with no grant for the caller's role returns `42501` ([Grants](backend-auth-grants-rls.md)); a table the caller has no policy for returns `[]` on a read, `PATCH` or `DELETE`, and 409 `WRITE_CONFLICT` on an `INSERT`.
- Code that needs to see rows across users should get them through a policy (for example an admins table, [backend-auth-policies.md](backend-auth-policies.md)) rather than a key that bypasses RLS.

In JavaScript or TypeScript app code, browser or Node (a page, a server, a script), use the SDK instead ([backend-sdk-client.md](backend-sdk-client.md)): it keeps the session and refreshes the JWT for you. Write the flow by hand only where the SDK can't be installed:

- From browser code, send `credentials: 'include'` on every `fetch` so the browser keeps the session cookie, and make sure the backend trusts the frontend's origin: its environment's own Amplify URLs and custom domains are trusted without an entry, and any other origin goes in `trustedOrigins` ([`amplify.jsonc` `backend.auth`](backend-auth-config.md), for the local stack and a deployed backend alike).
- Cache the JWT for less than its 15 minutes instead of fetching one per request; on a `401`, `GET /auth/token` once with the session cookie and retry the request.

## Calling as service_role

`service_role` bypasses RLS: use it from server code, scripts and your own terminal only, never from browser or client code; say so whenever you show it. It is a SigV4-signed request, not a key, and needs no `apikey`.

- **Deployed backend:** call from server code with the SDK, `createClient(url, { awsCredentialsProvider })` (no key) or `createServerAdmin` ([backend-sdk-admin.md](backend-sdk-admin.md)). It signs as an identity in the backend's AWS account with `amplifygen3:Connect`, for the scope the backend verifies. The branch's own host names no AWS region, so the SDK signs for `AWS_REGION` ([backend-sdk-admin.md](backend-sdk-admin.md)). A signed request's body is limited to 1 MiB, on a deployed backend and the local stack; a larger one is refused with 413 `PAYLOAD_TOO_LARGE`, so split large writes. On a deployed backend, one over 64 KiB can get a 503 `SERVICE_UNAVAILABLE` while the backend is busy: retry after a short wait.
- **Local stack, raw HTTP:** the signature is not verified, nor its scope, so any credentials, region and service name work:

  ```bash
  curl -s --aws-sigv4 "aws:amz:us-east-1:local" --user "local:local" "$API/rest/notes"
  ```

  In Postman, choose **AWS Signature** on the request's Authorization tab and enter any values. An `apikey` is optional locally; if sent it must be `hpk_v1.local`, and any other value is refused with a 401.

## Query patterns

- **Upsert:** `POST /rest/items?on_conflict=sku` with `Prefer: resolution=merge-duplicates` updates the row whose unique `sku` matches instead of failing with `409` `WRITE_CONFLICT` (the `23505` is on a `database` line from the same moment). The column needs a unique constraint, and the caller needs a SELECT, an INSERT and an UPDATE grant and policy: without the SELECT policy every upsert is refused with 409 `WRITE_CONFLICT` (the row-level security violation is on a `database` line from the same moment), a new row included.
- **Check a query plan** with `aws amplifygen3 local db query "explain analyze select ..."` (or `db query` on a deployed backend), and run `local db lint` (or `db lint`), which flags tables with no primary key, foreign keys with no index, and the row level security problems listed in [backend-database-local.md](backend-database-local.md#commands); `--level performance` adds policies that call `auth.uid()` for every row instead of once as `(select auth.uid())` (`auth_rls_initplan`), and permissive policies that duplicate each other (`multiple_permissive_policies`).
