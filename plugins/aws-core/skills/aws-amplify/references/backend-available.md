# What Is Available

The backend's commands by area, each with its reference, and what to offer when a feature isn't available: say it isn't available, offer the alternative, and don't guess at a command for it.

| Area | Commands | Reference |
|---|---|---|
| Scaffold a backend | `local init --type fullstack`; `local backend add` in an app with its `amplify.jsonc` | [local init](backend-local-setup.md#local-init), [local backend add](backend-local-setup.md#local-backend-add) |
| Run it locally | `local run`, `local status`, `local logs`, `local stop`, `local destroy` | [run](backend-local-run.md), [commands](backend-local-commands.md) |
| Schema changes | `local migration create\|apply\|list`, `local backend seed`, `local reset`, `local gen-types`; for a deployed backend `migration list` and `backend gen-types` | [create](backend-migrations-create.md), [applied](backend-migrations-applied.md), [seed, types](backend-migrations-seed-types.md) |
| Direct SQL; server code or an ORM on Postgres (`@aws-amplifygen3/db-js`) | `local db query\|token\|connect\|dump\|lint\|inspect\|report`; for a deployed backend `db ...` and `backend seed` | [local](backend-database-local.md), [cloud](backend-database-cloud.md), [ORM](backend-database-orm.md) |
| Postgres on the backend: what differs (managed server, an allowlist of extensions, schemas of your own, CLI diagnostics) and the checks before finishing a migration | `db query`, `db inspect`, `db report` | [backend-postgres-best-practices.md](backend-postgres-best-practices.md) |
| Keys for a deployed backend | `backend publishable-key list\|get\|revoke` | [backend-auth-keys.md](backend-auth-keys.md#keys-for-a-deployed-backend) |
| Sign-in users | `backend user create\|list\|get\|edit\|delete` for a deployed backend; `local backend user` with the same verbs for the local stack | [backend-auth-users.md](backend-auth-users.md) |
| Sign-in, authorization, grants and the Data API | `amplify.jsonc` `backend.auth`, RLS policies in migrations (audit them with `local db lint`), `/auth` and `/rest` endpoints | [config](backend-auth-config.md), [sign-in](backend-auth-signin.md), [grants, RLS](backend-auth-grants-rls.md), [policies](backend-auth-policies.md), [Data API](backend-auth-data-api.md) |
| App code (client SDK) | `@aws-amplifygen3/backend-client-js`, `createClient`, `createServerAdmin` | [client](backend-sdk-client.md), [auth](backend-sdk-auth.md), [admin](backend-sdk-admin.md) |
| A web page with sign-in, end to end (Vite, Next.js, Nuxt, SvelteKit, Astro): table, trusted origins, env vars in browser code, a check script | `local init`, `local run`, `deploy` | [backend-page-with-login.md](backend-page-with-login.md) |
| Add a backend to an app already deployed, or remove one | `local backend add`, then `deploy` or `app edit --backend add`; `deploy --allow-destroy` | [backend-add.md](backend-add.md), [backend-remove.md](backend-remove.md) |
| AI text stream | `bedrock` integration, `streamText` | [integration-aws.md](integration-aws.md#streaming-responses) |
| Errors | error `kind` → fix | [backend-troubleshooting-stack.md](backend-troubleshooting-stack.md), [backend-troubleshooting-commands.md](backend-troubleshooting-commands.md) |

The **`local`** group works against the local stack. A deployed backend is driven by `deploy` (it adds the backend and applies `migrations/` and `amplify.jsonc` `backend.auth`; `--allow-destroy` deletes it with every environment's data, so only with the user's go-ahead), the **`backend`** group (`info`, `publishable-key`, `user` (a `delete`, and a `create` or `edit` in `production`, only with the user's go-ahead), `seed`, `gen-types`, `resume`, `restore-window`, `restore`), and the top-level **`db`** (`token|connect|query|lint|dump|inspect|report`), **`migration list`** and **`branch`** (`list`, `get --name <branch>`, and `delete --name <branch>`, which deletes that branch's data for good: only with the user's go-ahead). There is no `backend db`, `backend branch` or `backend endpoint`. Confirm any flag with `aws amplifygen3 <group> <command> help`.

## Not available

| Asked for | Offer instead |
|---|---|
| A new branch that starts with another branch's rows or users | reference data every branch needs goes in a migration, which each branch's first deployment applies |
| One app using another app's backend: there is no `backend` integration type (`dsql`, `s3`, `bedrock`, `custom` only) | that backend's URL (its deployment's `AMPLIFY_BACKEND_URL`) and a publishable key as the second app's variables (`aws amplifygen3 var set`; neither is a secret), passed to `createClient`, and, for calls from its pages, the second app's origins in that backend's `trustedOrigins`. A `custom` integration also carries them, but only on an environment in `full` role-permissions mode ([integration-custom.md](integration-custom.md)) |
| File storage (the CLI has no `storage` or bucket commands) | the `s3` integration for an existing bucket |
| A publishable key per client, or one for another identity provider's tokens | none: every client uses the key deployments inject; `deploy --create-publishable-key` replaces it (a rotation) |
| Pausing a backend (on the free plan the service pauses an unused one: [Environments and branches](backend-environments.md)) | none; `backend resume` brings a paused backend back, except one still over a plan limit (storage or BCU-hours) |
| A deployed backend's auth email from the app's own sender or templates (by default a shared no-reply address) | the app's own SMTP server, `platform.customEmail.smtp` ([backend-auth-signup-email.md](backend-auth-signup-email.md)) |
| Email from the app itself, such as a booking or order confirmation (the backend sends auth email only) | send it from the app's server code with an email provider such as Amazon SES, a separate setup: say so first ([backend-auth-signup-email.md](backend-auth-signup-email.md)) |
| Importing existing users with their passwords, from Supabase or another auth service (the admin API takes only a new plaintext password, never a hash) | create each user with `createServerAdmin(...).createUser({ email, name, data: { emailVerified: true } })` and let them set a password through password reset (`auth.requestPasswordReset`) ([backend-sdk-admin.md](backend-sdk-admin.md)) |
| Trusting an origin Amplify does not host, such as a dev server you start yourself, without an entry (each environment's own URLs and custom domains ARE trusted by its backend: [sign-in](backend-auth-config.md)) | list it in `trustedOrigins` in `amplify.jsonc` `backend.auth` |
| A backend with no website, such as only a mobile app's API (every app needs a web frontend, `FRONTEND_REQUIRED`) | the backend with a static page in `public/` as its frontend ([backend-start.md](backend-start.md#choosing-the-app-shape)) |
| Declarative schema (diff/sync) | write migrations |
| Postgres extensions outside [the allowlist](backend-postgres-best-practices.md), such as `pg_cron`, `dblink`, `postgres_fdw` and `pg_stat_statements` (`create extension` fails the deploy with `42501`) | built-in SQL: `ilike`, full-text search (`to_tsvector`/`to_tsquery`), arrays and JSONB |
| `plv8`, `postgis` or `postgis_raster` on the local stack, or another extension the local image lacks (a migration that creates one fails `local run` with `migration_failed`) | offer a backend in the cloud for that schema: it has every extension on [the allowlist](backend-postgres-best-practices.md) |
| Cron or scheduled jobs, edge or serverless functions, managed realtime subscriptions, WebSockets (a handshake gets `400`: [troubleshooting-runtime.md](troubleshooting-runtime.md#timeout-issues)) | a scheduled job outside the backend calling the Data API; client polling |
