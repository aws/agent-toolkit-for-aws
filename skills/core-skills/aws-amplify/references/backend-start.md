# Backend: Where to Start

Start locally unless the user asks for it hosted: `local init --type fullstack`, `local run`, a migration with its grants, RLS and policies, then `deploy` to `preview`. Every app needs a web frontend: `create`, and `deploy` without `--prebuilt <dir>`, refuse a `backend` block with no `deploy` block. SQL in `schema/` is never read, and `.secrets/` is never committed.

An Amplify Gen 3 app can own a **backend**: managed Postgres with sign-in, row level security (RLS), and a PostgREST-compatible Data API behind one endpoint. You develop it on a local stack in Docker (`aws amplifygen3 local` commands), then provision it in the cloud with `create` or `deploy`.

**Where to start when the user doesn't say:** locally, with the steps below, and deploy when they want it online. Go to the cloud first only when they ask for it hosted or deployed. If Docker isn't available, say so and offer the cloud rather than switching to it: it creates a real app in their account. If they take it, `deploy` once and point the dev server at that backend in the app's local env file (`.env.local` for Next.js): `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY`, both under `EnvironmentVariables` in `deployment get --id <id> --output json` ([endpoint](backend-endpoint.md)). When they plan to host on Amplify Gen 3 but ask for their own Postgres now (docker compose, a `pg` pool), recommend this local stack instead, in a sentence: it runs in Docker too, and its migrations, sign-in and RLS deploy unchanged, while a compose database and hand-made sign-in are rebuilt on deploy day. Build what they asked for only if they still want it.

## Coming from Supabase

The anon key is the publishable key, sent as `apikey` (never as `Authorization: Bearer`); `service_role` is a SigV4-signed call (`createServerAdmin`, [admin SDK](backend-sdk-admin.md)), with no secret key; `auth.users` is `auth."user"`, whose id is `text` (an owner column is `text not null default auth.uid()`, and may reference it: [rule 10](backend-migrations-create.md#rules)), which the Data API doesn't expose; a new table has no grants until a migration grants it; RLS policies are the same Postgres policies, with `auth.uid()` returning `text`. The app writes a user's profile row once, at first sign-in, not on every read (`backend.from('profiles').upsert({ id: session.user.id, ... })`, insert policy `with check (id = (select auth.uid()))`): a migration can't add a trigger on `auth."user"`. Users can't be imported with their passwords ([Not available](backend-available.md#not-available)).

## Choosing the app shape

`aws amplifygen3 local init --type <type>` writes `amplify.jsonc` with the right blocks active. Each block that does not apply is **commented out**, not omitted, so a later `init` can switch it on. A folder with no app yet (no `package.json` or `index.html`) gets no `deploy` block.

| Goal | Command | `amplify.jsonc` |
|---|---|---|
| Website only (default) | `aws amplifygen3 local init` or `aws amplifygen3 create` | `local init`: `deploy` active, `backend` commented out. `create`: `deploy` only, no `backend` block |
| Website + database + sign-in | `aws amplifygen3 local init --type fullstack` | `deploy` and `backend` active |
| A backend with no website of its own (for example a mobile app's) | Not available (below). The smallest is a static page: `aws amplifygen3 local init --type fullstack` in a folder with `public/index.html` and no `package.json` | `deploy` publishes `public/` with no build, `backend` active |
| Add a backend to an existing web app | `aws amplifygen3 local backend add` in the existing project (the same as `local init --type fullstack`), then the steps in [Add a backend](backend-add.md) | keeps `name`, `env` and `deploy`, uncomments `backend`, and drops comments and other top-level keys such as `routes` |

**Every app needs a web frontend.** `create`, and `deploy` without `--prebuilt <dir>`, refuse an `amplify.jsonc` with a `backend` block and no (or an empty) `deploy` block, before uploading anything (exit `252`: `amplify.jsonc has a 'backend' block and no (or an empty) 'deploy' block: every app needs a web frontend, so nothing was created or deployed.`). So don't comment `deploy` out to deploy a backend alone. `deploy --prebuilt <dir>`, a built site, also uploads the `migrations/` folder beside `amplify.jsonc` ([CI/CD](deployment-ci-cd.md)). For a backend whose users never open a website, say so and offer the static page above ([A plain HTML site](getting-started.md#framework-adapters)): a plain `deploy` publishes it and applies the migrations. `deploy` runs the `deploy` block's build (`deploy.install`, `deploy.build`, then uploads `deploy.output_directory`), so an `npm run build` block in a project without a `package.json` fails `BUILD_FAILED`.

## The usual workflow

1. `aws amplifygen3 local init --type fullstack`. It scaffolds `migrations/` and `.secrets/`, and, with a `package.json`, adds the client SDK packages. `--app <name>` names the app (default: `amplify.jsonc`'s `name`, else the folder's; `--name` is `create`'s flag). Its flags, and what `--force` overwrites: [local init](backend-local-setup.md#local-init).
2. `aws amplifygen3 local run` starts the stack in Docker, then the web app's dev server, whose origin the backend trusts. It applies pending migrations as it starts, after a `git pull`, a clone or `local destroy` too. With no web app yet it starts only the backend, or, with an active `deploy` block, no `package.json` and no `index.html`, stops with `no_frontend` once it is up: add the web app, then `local init --type fullstack` and `local run` again.
3. `aws amplifygen3 local migration create --description "create notes"`, then write the table, its grants, `enable row level security` and its policies in the new file ([its template](backend-migrations-create.md) has them all).
4. `aws amplifygen3 local migration apply`, then `local migration list` to confirm nothing is pending.
5. Optional: sample rows in `seed.sql` and `local backend seed`; types with `local gen-types --output-file ...`.
6. Test the policies as `authenticated` and `anon` ([Testing policies](backend-auth-policies.md#testing-policies)).
7. `aws amplifygen3 deploy` (no `-e`: `preview`, the default), [check it](backend-deploy.md), and only then, with the user's go-ahead, `deploy -e production`.

## Project files

| File | Commit it? | What it is |
|---|---|---|
| `amplify.jsonc` | yes | App config: `name`, `env`, `deploy`, `backend` (its `auth` holds the sign-in settings, local and deployed) |
| `migrations/*.sql` | yes | The schema. The only SQL any command applies |
| `seed.sql` | yes (optional) | Sample data for `local backend seed` |
| `amplify.local.json` | **never** | This machine's local state: `project.name` (it names the Docker container and volumes) and the `endpoint`, `db_url`, ports and image `local run` records. `local init` and `local run` add it to `.gitignore`. A clone or worktree has none until `local run` or `local init` writes one; a new stack starts empty: migrations apply, `seed.sql` does not (`local backend seed`). A copy committed earlier stays tracked until `git rm --cached amplify.local.json` |
| `.amplify/` | **never** | Build output of the framework adapters. `create` and `local init` add `/.amplify/` to `.gitignore` when `deploy.output_directory` is `.amplify` |
| `.secrets/` | **never** | `db_password` (local database password) and `client_secrets.env` (provider secrets). `local init` adds `.secrets/` to `.gitignore` |
| `schema/`, `snapshots/` | harmless | **Not read by any command** (`local init` doesn't create them). Put SQL in `migrations/`, not `schema/` |
