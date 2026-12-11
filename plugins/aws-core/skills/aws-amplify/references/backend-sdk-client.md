# Backend Client SDK (`@aws-amplifygen3/backend-client-js`)

`npm install @aws-amplifygen3/backend-client-js`; `createClient(url, publishableKey)` in browser code, with the URL and key inlined when the app builds; `createClientFromEnv()` only on the server. Queries are PostgREST-style and resolve to `{ data, error, ... }`: check `error`; `[]` from a policy is not an error.

The JavaScript/TypeScript client for an Amplify Gen 3 backend: one client for the Data API (`/rest`, PostgREST-compatible) and sign-in (`/auth`). It wraps the HTTP calls in [backend-auth-data-api.md](backend-auth-data-api.md), so the keys, roles and RLS rules ([keys](backend-auth-keys.md), [grants and RLS](backend-auth-grants-rls.md)) apply unchanged.

## Install

```bash
npm install @aws-amplifygen3/backend-client-js
```

It brings `@aws-amplifygen3/auth-js` and `@aws-amplifygen3/postgrest-js`, ships ESM and CommonJS with TypeScript types, needs Node 22.12 or newer, and installs from the public npm registry.

In a project with a `package.json`, `local init --type fullstack` adds `backend-client-js`, `auth-js`, `postgrest-js` and `db-js` to it with the package manager the lock file names (`--skip-install` opts out). `local init` writes no `package.json`: without one, run `npm init -y` first, then install. Let `npm install` resolve the version; don't write a version range into `package.json` by hand: a guessed range answers `ETARGET`, `notarget No matching version found`. App code and scripts, a one-off Node script included, use the SDK, not raw `fetch` calls to `/rest` and `/auth`. Server code that queries Postgres itself, or through an ORM, uses `db-js` ([ORMs](backend-database-orm.md)).

## Create a client

```ts
import { createClient, createClientFromEnv } from '@aws-amplifygen3/backend-client-js'

// Explicit: works in the browser and on the server.
const backend = createClient(backendUrl, publishableKey)

// Server-side only (Node, SSR, Lambda): reads AMPLIFY_BACKEND_URL and AMPLIFY_BACKEND_PUBLISHABLE_KEY.
const backend = createClientFromEnv()
```

| Where | URL | Key |
|---|---|---|
| Local stack | `local.endpoint` in `amplify.local.json` (printed by `local run`) | `hpk_v1.local` |
| Deployed | `AMPLIFY_BACKEND_URL`, injected into every deployment of an app with a backend | `AMPLIFY_BACKEND_PUBLISHABLE_KEY` (a long JWT) |

- `createClientFromEnv()` reads exactly those two names, ignoring `VITE_*`, `NEXT_PUBLIC_*` and other prefixes, and throws `createClientFromEnv() requires the <NAME> environment variable to be set.` naming the missing one (`AMPLIFY_BACKEND_URL` when both are, as in a browser bundle). In browser code, pass the URL and key to `createClient`, inlined when the app builds (Next.js `env`, Vite `define`: [recipe](backend-page-with-login.md#4-the-backend-url-and-key-in-browser-code)), so no `var set` and no second deploy; the publishable key is safe to ship to the client: it only grants `anon` (or the signed-in user's role), so each table's row level security protects the data. `createClientFromEnv({ awsCredentialsProvider })` needs only `AMPLIFY_BACKEND_URL`.
- `createClient` rejects plain `http://` to anything but a loopback host (`` ... would expose credentials; use https://. For an aliased local backend, pass `local: true` ``). `http://localhost:<port>` is fine for the local stack.
- In a browser, the backend must trust the page's origin. A deployed backend already trusts its environment's own Amplify URLs and custom domains; list any other origin in `amplify.jsonc` `backend.auth` `trustedOrigins`, which the local stack and a deployed backend both read ([backend-auth-config.md](backend-auth-config.md)), or the browser blocks the SDK's calls to `/auth` with a CORS error.
- One client covers both roles: it is `anon` until a user signs in through `backend.auth`, then sends that user's JWT on every request ([backend-sdk-auth.md](backend-sdk-auth.md)); no option sets this.

## Read and write rows

The query builder is PostgREST's (`postgrest-js` 2.x style). Every call resolves to `{ data, error, count, status, statusText, success }`; check `error` rather than catching.

```ts
const { data, error } = await backend.from('notes').select('id, body')
await backend.from('notes').insert({ body: 'hello' }).select()            // .select() returns the new row
await backend.from('notes').update({ body: 'edited' }).eq('id', 1).select()
await backend.from('notes').delete().eq('id', 1).select()
const { data: note } = await backend.from('notes').select('*').eq('id', 1).single()   // or .maybeSingle()
const { count } = await backend.from('notes').select('*', { count: 'exact', head: true })
await backend.rpc('my_function', { arg: 1 })
await backend.from('profiles').upsert({ id, name }, { onConflict: 'id' })   // grants and policies: backend-auth-data-api.md
```

Errors are `{ code, details, hint, message }`, plus `requestId` (the response's `x-request-id`) when the backend answered. `aws amplifygen3 logs get --log-type access --filter '{ $.request_id = "<id>" }' --since 1h` finds that request when the environment's sampled access log kept it ([logs.md](logs.md#find-one-backend-request)); so does `trace_id` unless server code sent `x-amplify-trace-id`; auth errors carry `error.requestId` too.

| `code` | HTTP | Meaning |
|---|---|---|
| `PGRST205` | 404 | The table does not exist (or its migration is not applied), or was created outside a migration and the schema cache has not reloaded |
| `PGRST116` | 406 | `.single()` matched zero or several rows |
| `42703` | 400 | Unknown column |
| `42501` | 401 / 403 | Permission denied: a table with no grant answers 401 to `anon` and 403 to a signed-in user (`permission denied for ...`, with a GRANT hint). |
| `WRITE_CONFLICT` | 409 | The backend's answer, deployed or local, to a write refused by a unique, foreign-key or exclusion constraint (`23505`, `23503`, `23P01`) or a row-level security policy (`42501` `new row violates row-level security policy`). `service_role` gets the cause's own code; other callers aren't told which: a `database` line of the same moment and `branch` has the SQLSTATE and the constraint (for an RLS refusal, the table) ([access log](debugging-access-log.md#access-log-backend-lines)). |
| `PGRST202` | 404 | Unknown function in `rpc` |
| `DB_UNAVAILABLE` | 503 | The branch's database is restarting (a failover or maintenance). The SDK resends the call itself after `Retry-After`, up to 4 sends in all (3 for a client with `awsCredentialsProvider`), then returns this `error`. A plain `fetch` gets the same 503 with `Retry-After` and does not retry: resend after it, or use the SDK. `/auth` answers the same case with `DATABASE_UNAVAILABLE` (or `DATABASE_CONNECTION_LIMIT`), which auth-js re-sends by itself for up to 30 s |

An RLS policy that matches no row is not an error: reads return `[]`, and updates/deletes return `[]` and change nothing ([backend-troubleshooting-data.md](backend-troubleshooting-data.md)).
