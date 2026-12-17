# Backend (Database, Auth, Data API)

An Amplify Gen 3 app's backend is managed PostgreSQL 17 (Aurora PostgreSQL when deployed; the local stack runs PostgreSQL 17 too; `aws amplifygen3 db query "select version()"`, or `local db query`, shows the running one) with sign-in, RLS and a Data API. Find the task here (this file names each `backend-*.md`) and read the files it names in one step; a feature none of these files covers isn't available (`backend-available.md`): say so and offer what exists.

File names are topics, not commands. A deployed backend uses `deploy`, the top-level `db`, `migration list` and `branch`, and `backend info|user|publishable-key|seed|gen-types|resume|restore-window|restore`; there is no `backend db`, `backend branch` or `backend endpoint` ([backend-available.md](backend-available.md)).

| Task | File |
|---|---|
| Where to start (local or cloud), app shape, the usual workflow, project files, coming from Supabase | `backend-start.md` |
| The commands by area; what isn't available (such as one app using another app's backend) and what to offer instead | `backend-available.md` |
| First deploy: creating the backend, what `deploy` applies, database settings, production | `backend-deploy.md` |
| Add a backend to an app that is already deployed: `local backend add`, then a CLI `deploy` or `app edit --backend add` | `backend-add.md` |
| Remove a backend: `deploy --allow-destroy` or `app edit --backend remove`, and what it deletes | `backend-remove.md` |
| Branches per environment, `deploy --branch-arn`, database usage, pausing, `backend restore`, deleting | `backend-environments.md` |
| The endpoint, its `AMPLIFY_BACKEND_*` variables, the deployed URL and key in a shell | `backend-endpoint.md` |
| Docker or Finch; `local init` and `local backend add`: flags and what they write | `backend-local-setup.md` |
| `local run`: image, ports, migrations at start, config changes | `backend-local-run.md` |
| `local run` output, the local console, Mailpit, the dev server's port and variables | `backend-local-dev-server.md` |
| `local status`, `logs`, `stop`, `destroy`; JSON output and exit codes | `backend-local-commands.md` |
| Add a table: migration rules, create and apply, a template with the grant, RLS and owner-only policies | `backend-migrations-create.md` |
| Which migrations are applied; why a deploy's migration failed | `backend-migrations-applied.md` |
| Seed data, `local reset`, TypeScript types | `backend-migrations-seed-types.md` |
| Grants and the RLS checklist: the rules, their failure modes, and `db lint`, which finds a table with RLS off | `backend-auth-grants-rls.md` |
| Policy patterns beyond owner-only; test access rules as users, locally or deployed | `backend-auth-policies.md` |
| Roles, JWT claims, publishable keys | `backend-auth-keys.md` |
| Sign-in settings (`backend.auth`), `trustedOrigins`, providers, secrets | `backend-auth-config.md` |
| `/auth` calls, social sign-in, `Origin`, Managed Sign-in Page | `backend-auth-signin.md` |
| Custom auth email templates, auth emails in other languages, `INVALID_TEMPLATE` | `backend-auth-email-templates.md` |
| Email verification, invite-only sign-up, the app's name in auth email, auth and app email | `backend-auth-signup-email.md` |
| Data API over HTTP: filters, row limits, `service_role` (SigV4) calls, upsert, query plans | `backend-auth-data-api.md` |
| Sign-in users: `backend user`, test users | `backend-auth-users.md` |
| SDK: install, `createClient`, reading and writing rows | `backend-sdk-client.md` |
| SDK sign-in calls, password reset, `session.user`, cookie or token mode, the signed-in user in server code and the app's own API routes (`createServerAuth`) | `backend-sdk-auth.md` |
| Signing a user in from server code (a server action, a route handler): the session cookie to set, its local and deployed names; after a server-side sign-in, the next page reads the user as signed out | `backend-sdk-server.md` |
| `createServerAdmin`, a `service_role` client | `backend-sdk-admin.md` |
| `local db` commands | `backend-database-local.md` |
| `db` commands on a deployed backend, the psql client | `backend-database-cloud.md` |
| How a cloud `db` command logs in (the Postgres relay, `db token`), and `db connect` with the user's AWS identity | `backend-database-connect.md` |
| Server code or an ORM on Postgres (`db-js`) | `backend-database-orm.md` |
| Postgres differences, extensions, checks before finishing a migration | `backend-postgres-best-practices.md` |
| A web page with sign-in, end to end | `backend-page-with-login.md` |

Errors: gather evidence before changing anything, and stop after two or three failed attempts to report what you found instead of looping.

| Error | File |
|---|---|
| A deployed backend call, page or migration fails or is slow: read the backend access lines, the database log and the metrics first | `debugging.md`, `metrics.md` |
| First checks; the local stack doesn't start or isn't running (container runtime, image pull, ports, `not_running`, `connection_error`, `not_initialized`); a dev server with no backend URL | `backend-troubleshooting-stack.md` |
| Other local `kind`s (`invalid_config`, `invalid_auth_config`, `checksum_mismatch`, `seed_not_found`, `confirmation_required`, `image_too_old`); the local gateway's 401 codes | `backend-troubleshooting-commands.md` |
| `[]` though rows exist, `42501`, permission denied | `backend-troubleshooting-data.md` |
| CORS, `INVALID_ORIGIN`, sign-in settings, local email, sign-in 429 | `backend-troubleshooting-auth.md` |
| Deployed: signed calls refused, `THROTTLED`, `REQUEST_BLOCKED`, VPC; a cloud `db` command that can't log in (the relay refuses the sign-in, `AWS Sign-In refused the token request`, `Cannot connect to the database of <branch-arn>`, Docker not running) | `backend-troubleshooting-deployed.md` |
| A deploy failed: `MIGRATION_FAILED` by message, `INTERNAL_SERVICE_ERROR`, `BINDING_RESOLUTION_FAILED`, no backend after `create`; refused before the upload (`every app needs a web frontend`, `backend.auth in amplify.jsonc is not valid`) | `backend-troubleshooting-deploy-failures.md` |
