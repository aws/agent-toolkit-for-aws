# A Page with Sign-in: the Whole Recipe

The steps for a web page whose users sign up, sign in and see only their own rows, on the local stack and then deployed. Each step links to the reference that has the detail; follow them in order rather than building a test rig of your own.

## Contents

- [1. Scaffold](#1-scaffold)
- [2. The table](#2-the-table)
- [3. Trusted origins](#3-trusted-origins)
- [4. The backend URL and key in browser code](#4-the-backend-url-and-key-in-browser-code)
- [5. The client and the page](#5-the-client-and-the-page)
- [6. Run it locally and check it](#6-run-it-locally-and-check-it)
- [7. Deploy](#7-deploy)

## 1. Scaffold

In the web app's directory (it needs a `package.json`): `aws amplifygen3 local init --type fullstack`. It writes `amplify.jsonc`, `migrations/` and `.secrets/` (email and password sign-in is on by default), and installs the client SDK ([local init](backend-local-setup.md#local-init)).

## 2. The table

`aws amplifygen3 local migration create --description "create notes"`, then in the new file:

```sql
create table public.notes (
  id bigint generated always as identity primary key,
  owner_id text not null default auth.uid(),    -- text, and no (select ...) in a DEFAULT
  body text not null,
  created_at timestamptz not null default now()
);
create index notes_owner_id_idx on public.notes (owner_id);
alter table public.notes enable row level security;
create policy "own_select" on public.notes for select to authenticated using ((select auth.uid()) = owner_id);
create policy "own_insert" on public.notes for insert to authenticated with check ((select auth.uid()) = owner_id);
create policy "own_update" on public.notes for update to authenticated
  using ((select auth.uid()) = owner_id) with check ((select auth.uid()) = owner_id);
create policy "own_delete" on public.notes for delete to authenticated using ((select auth.uid()) = owner_id);
grant select, insert, update, delete on public.notes to authenticated;
```

`local run` applies it as it starts; on a running stack, `aws amplifygen3 local migration apply`. A failed migration stops there, so read the error before going on ([backend-migrations-create.md](backend-migrations-create.md)).

## 3. Trusted origins

A deployed backend trusts its environment's own Amplify URLs and custom domains without an entry, so `trustedOrigins` is for origins Amplify does not host. `local run` makes the local backend trust the dev server it starts without an entry either, so start the app with plain `aws amplifygen3 local run`: its dev server's origin needs no entry. A dev server started any other way is not trusted unless its origin is in `trustedOrigins`: its browser calls then fail with only "Failed to fetch", and a preflight shows no `access-control-allow-origin`. To keep it off production, give production its own `env.production.backend.auth`: the local stack doesn't read it, and it replaces the root block there. Each `auth` object keeps `emailAndPassword` on: one without it turns password sign-in off ([sign-in configuration](backend-auth-config.md)):

```jsonc
// amplify.jsonc, inside "backend": { ... }
"auth": {
  "appName": "Acme Notes",  // recommended: the name the app's users see
  "emailAndPassword": { "enabled": true },
  // Only origins Amplify does not host, such as a site hosted elsewhere.
  "trustedOrigins": ["https://www.example.com"]
}
```

The sites Amplify hosts for an environment need no entry at all: its `Visit:` URL, its custom domains and its recent preview URLs reach its backend with the deployment and are trusted from then on, and a `trustedOrigins` you set is added to them, not swapped for them. So list only origins Amplify does not host -- a dev server you start yourself, a site hosted elsewhere. Don't list `https://*.amplify.app`: `deploy` refuses it, as it would trust every app on that domain ([sign-in configuration](backend-auth-config.md)), and a token-mode redirect sign-in hands its session only to an exact entry. On an origin that only a wildcard entry (such as `https://*.example.com`) covers, a token-mode app gets no session from a redirect: an OAuth sign-in from the SDK is refused with 400 `TOKEN_MODE_CALLBACK_REQUIRED`, an emailed link comes back signed out, and the Managed Sign-in Page signs the user in but then shows `INVALID_REDIRECT_URI` instead of returning. Cookie mode is not affected. The Managed Sign-in Page takes a `redirectUri` on the `Visit:` URL, a custom domain or a recent preview URL without an entry; an older preview URL, or any origin Amplify doesn't host, needs its exact origin listed ([sign-in](backend-auth-signin.md#managed-sign-in-page)). `localhost` and `127.0.0.1` are different origins. An origin that is neither the app's own nor listed gets a CORS error or `403 INVALID_ORIGIN` from `/auth` ([sign-in configuration](backend-auth-config.md)).

`local run` prints the dev server's port (`Starting frontend dev server on port N: <command>`), and the local backend trusts that origin. A `dev` script that runs `vite` (SvelteKit's `vite dev` too) or `astro` gets `--port` from 5173 or 4321 (Vite also `--strictPort`); Next.js and Nuxt get `PORT`, the next free port from 3000 that the backend doesn't use (3000 in a new project, whose gateway is on 3001). When the first port is taken, `run` takes the next free one, so the printed port is the page's origin.

## 4. The backend URL and key in browser code

`local run` and every deployment of an app with a backend set `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY` for the build and the dev server, without a public prefix. A browser bundle only gets them through the framework config. Both are safe in browser code; never inline anything that grants `service_role`.

Vite, `vite.config.ts`:

```ts
import { defineConfig } from 'vite'

export default defineConfig({
  define: {
    'import.meta.env.AMPLIFY_BACKEND_URL': JSON.stringify(process.env.AMPLIFY_BACKEND_URL ?? ''),
    'import.meta.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY': JSON.stringify(process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY ?? ''),
  },
})
```

SvelteKit and Astro build with Vite: add the same `define` to SvelteKit's `vite.config.ts` (next to `plugins`) or to Astro's `astro.config.mjs` as `vite: { define: { ... } }`. Leave `server.port` out of every Vite config: `local run` passes the first free port from 5173 with `--strictPort`, and a port the config pins is used even when another program holds it, which stops the dev server.

Next.js, `next.config.ts` (or `.mjs`), with `"dev": "next dev"` in `package.json` (`local run` gives it `PORT` and `--hostname localhost`, and the local backend trusts the origin it prints):

```js
export default {
  env: {
    AMPLIFY_BACKEND_URL: process.env.AMPLIFY_BACKEND_URL,
    AMPLIFY_BACKEND_PUBLISHABLE_KEY: process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY,
  },
}
```

Nuxt, `nuxt.config.ts`. Nuxt reads `process.env` here when the build or the dev server starts, and its server sends the values with each page:

```ts
export default defineNuxtConfig({
  runtimeConfig: {
    public: {
      amplifyBackendUrl: process.env.AMPLIFY_BACKEND_URL ?? '',
      amplifyBackendPublishableKey: process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY ?? '',
    },
  },
})
```

Step 5 reads them in browser code. `createClientFromEnv()` does not work in the browser ([backend-sdk-client.md](backend-sdk-client.md#create-a-client)).

## 5. The client and the page

Create one client for the page, on first use. It handles both sign-in and data: after sign-in it sends the user's JWT on each `from(...)` call (`Authorization: Bearer`) in either mode below, so step 2's policies apply to that user ([backend-sdk-auth.md](backend-sdk-auth.md)). Pass no `authMode`: the SDK keeps the session in the browser's cookie when the backend is on the page's own host (cookie mode), and in the client when it is on another host (token mode):

```ts
import { createClient } from '@aws-amplifygen3/backend-client-js'

let client: ReturnType<typeof createClient<any>> | undefined
export function backend() {
  if (!client) {
    const url = import.meta.env.AMPLIFY_BACKEND_URL
    const key = import.meta.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY
    client = createClient(url, key)
  }
  return client
}
```

- Same host (cookie mode): the local stack (`localhost` on another port). Other host (token mode): every deployment, whose backend has a host of its own, and a page served from somewhere else. A deployed page keeps the session in `localStorage` by default, not in the backend's cookie.
- A page whose Content-Security-Policy limits `connect-src` (or `default-src`) to `'self'` can reach only a backend on its own host, so on a deployment every call to the backend is blocked. List the backend's origin, from `AMPLIFY_BACKEND_URL`, in `connect-src` too.
- The two `const` lines above are for Vite, SvelteKit and Astro. In Next.js they read `process.env.AMPLIFY_BACKEND_URL!` and `process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY!`: without the `!`, `next build`'s type check fails. In Nuxt they are one line, `const { amplifyBackendUrl: url, amplifyBackendPublishableKey: key } = useRuntimeConfig().public`, in a file in the app's `composables/` directory, where Nuxt imports `useRuntimeConfig` and `backend` for you.
- Next.js, Nuxt and SvelteKit also render the page on the server, where the client has no browser session, so call `backend()` only from browser code: an effect in `'use client'` code (Next.js), `onMounted` (Nuxt), `onMount` (SvelteKit), or an event handler, never while the page renders. In Astro, call it from a `<script>` in the page, which Astro bundles for the browser, not from the frontmatter between the `---` lines, which runs on the server or at build.
- Calls: `backend().auth.signUp.email({ email, password, name })`, `backend().auth.signIn.email({ email, password })`, `backend().auth.signOut()`, and `backend().from('notes').insert({ body })` / `.select('id, body')`. Each resolves to `{ data, error }` (`signOut()` to `{ error }`): show a plain sentence for an error instead of throwing (map `error.code`; `error.message` is for logs).
- `backend().auth.getSession()` resolves to `{ data: { session } }`, and the user is `data.session?.user` (`null` when signed out). Call it on load to render the signed-in state after a reload, from inside a function or an effect: a top-level `await` fails `vite build` on Vite 6 and older, whose default build target is `es2020` (or set `build.target: 'es2022'`). Render the page at once, with a short "Checking sign-in…" where the form goes, and switch to the form or the signed-in view when it resolves; don't hold the whole page back on it.

## 6. Run it locally and check it

`aws amplifygen3 local run` starts the stack, applies migrations and starts the dev server with the two variables set; open the origin from step 3. It keeps running in the foreground with the dev server, so run by an agent, start it in the background and wait for the dev server's ready line; don't start the backend and the dev server apart. Before saying the page works, send one preflight, `curl -si -X OPTIONS -H 'Origin: <page origin>' -H 'Access-Control-Request-Method: GET' <local endpoint>/auth/get-session`: it must return `access-control-allow-origin: <page origin>`. Then read the dev server's log for errors. After editing `backend.auth`, run `local run` again: the stack reads it only at boot. Run by an agent, Astro's `astro dev` can move itself to the background (it prints `Dev server running at ...`): `local run` then returns while the dev server keeps serving. Stop it with `npx astro dev stop` before each new `local run`: one left running keeps its port, so the new run plans another port that nothing serves. `local stop` does not reach it, since that `local run` has already returned.

Check the backend half with the SDK, not by hand. The script signs up two new test users on every run, so run it only against the local stack or a `preview` deployment, never `production`, and first tell the user it creates two test users that you delete afterwards, and wait for their go-ahead ([backend-auth-users.md](backend-auth-users.md)). Save it as `scripts/check-login.mjs` and run it with the two variables and a throwaway test password set: locally `AMPLIFY_BACKEND_URL=<local.endpoint> AMPLIFY_BACKEND_PUBLISHABLE_KEY=hpk_v1.local CHECK_LOGIN_PASSWORD="$(openssl rand -base64 18)" node scripts/check-login.mjs`.

```js
import { createClientFromEnv } from '@aws-amplifygen3/backend-client-js'

const password = process.env.CHECK_LOGIN_PASSWORD   // a throwaway test password, never committed
async function user(tag) {
  const backend = createClientFromEnv()   // in Node each client is its own session
  const email = `check-${tag}-${Date.now()}@example.com`
  console.log('test user:', email)          // delete each one afterwards
  for (const r of [await backend.auth.signUp.email({ email, password, name: tag }), await backend.auth.signIn.email({ email, password })])
    if (r.error) throw new Error(r.error.message)
  return backend
}
const a = await user('a'), b = await user('b')
const ins = await a.from('notes').insert({ body: 'only a sees this' }).select()
if (ins.error) throw new Error(`${ins.error.code} ${ins.error.message}`)
try {
  const own = (await a.from('notes').select('body')).data?.length
  const other = (await b.from('notes').select('body')).data?.length
  const anon = (await createClientFromEnv().from('notes').select('body')).data?.length ?? 0
  const ok = own === 1 && other === 0 && anon === 0
  console.log({ own, other, anon }, ok ? 'OK' : 'FAIL')
  process.exitCode = ok ? 0 : 1
} finally {
  if (ins.data?.[0]) await a.from('notes').delete().eq('id', ins.data[0].id)   // the test row goes too, pass or fail
}
```

`OK` means sign-up, sign-in and the owner-only policies work, not that the page does. The script deletes its test row itself. Then delete each `test user:` it printed, pass or fail: `aws amplifygen3 local backend user delete --email <email> --yes` locally, `aws amplifygen3 backend user delete --env <env> --email <email> --yes` on a deployment. For the page itself, `curl -s <page URL>` shows only that it is served. Check the page in a headless browser yourself ([Before You Hand Off](agent-workflows.md#before-you-hand-off)): sign up, add a row, reload and still be signed in, see the sign-in form give way to the signed-in view, sign out and sign in again. A style can keep a form on screen that the script never sees. A failure there is in steps 3 to 5, not in the backend.

## 7. Deploy

`aws amplifygen3 deploy` (the `preview` environment). It creates the backend if the app has none, applies `migrations/`, sends `amplify.jsonc` `backend.auth` and builds the site with the two variables set. With a new backend, the deployment waits `Queued`, up to an hour (then fails), while the branch's database is created ([Getting the backend into the cloud](backend-deploy.md)). Give the user the `Visit:` URL for the same browser check. The script from step 6 runs against the deployment, with the same go-ahead and the same cleanup, with its `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY` (`EnvironmentVariables` in `aws amplifygen3 deployment get --id <id> --output json`, once it has left `Queued`) and a new throwaway `CHECK_LOGIN_PASSWORD`, set as in step 6.

A fetch that runs no JavaScript (`curl`, a web-fetch tool) shows a working page and a broken one the same way, often a loading state. To check that the deployed page carries the backend, search the `Visit:` page's scripts for its `AMPLIFY_BACKEND_URL`: the inline `<script>` blocks (Nuxt puts it there) and the files the page links with `<script src>` or `rel="modulepreload"` (SvelteKit). None has it when the build didn't inline it (step 4), and the browser client then never reaches the backend. Fix step 4 and deploy again before you report it working. Production needs the user's go-ahead (`deploy -e production`).
