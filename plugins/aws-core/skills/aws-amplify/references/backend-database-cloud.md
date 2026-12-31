# Cloud Database (`db`)

`db query|connect|dump|lint|inspect|report|token` and `backend seed` act on a deployed backend (`--env`, default `preview`) through an admin login that bypasses RLS — the branch's Postgres relay, with an AWS Sign-In token ([backend-database-connect.md](backend-database-connect.md)) — and their writes are real (the user's go-ahead for production). The psql client runs from the local backend image while Docker or Finch runs; otherwise name a psql 16+.

The database's size and backup retention are not `db` commands: set them with `env edit --max-backend-capacity-units` / `--backup-retention-days`, or `backend.database` in `amplify.jsonc` ([backend-deploy.md](backend-deploy.md)).

The `local db` commands ([their flags and output](backend-database-local.md#commands)) exist for a deployed backend too, as the top-level `aws amplifygen3 db query|connect|dump|lint|inspect|report|token` (there is no `backend db`), plus `aws amplifygen3 backend seed` to run `seed.sql` (or `--file`). One output difference: `db query` prints a table even when its output is piped, and the rows as JSON only with `--output json` (or `--query`), where `local db query` switches to JSON on a pipe.

```bash
aws amplifygen3 db query "select count(*) from public.notes"          # preview by default
aws amplifygen3 db inspect table-stats --env production
aws amplifygen3 backend seed --file seed.sql
```

- **Target:** `--env` (default `preview`) uses that environment's backend branch. `--branch-arn <arn>` (the `ARN:` line of `branch get --name <branch>`, or `BranchArn` in `branch list --output json`) or `--deployment-id <id>` picks one directly. When the environment has several branches, the command asks which one to use (a menu on a terminal, a numbered prompt otherwise); under `CI=true`, which the CLI sets itself when it recognizes an agent session, it exits `252` and lists their ARNs: pass one with `--branch-arn`. The same goes for `db report`, `db inspect` and `backend seed`.
- **Login:** each cloud `db` command, `backend seed` and `backend gen-types` connects through the branch's Postgres relay, with an AWS Sign-In token as the password; there is no direct connection. `db token` and a lapsed sign-in: [backend-database-connect.md](backend-database-connect.md).
- **Who it connects as:** the admin role `amplify_admin` (as the `local db` commands do; `db token` prints it, the `Username` of `Backend.DatabaseConnection`). It does not log in as `anon` or `authenticated`. It can't switch roles (`set role authenticated` fails: `permission denied to set role "authenticated"`), of the sign-in tables reads only `auth."user"`'s `id`, `name`, `email`, `"emailVerified"` and `"createdAt"` (manage users with `backend user`, `local backend user` on the local stack). `amplify_admin` owns every table your migrations create, so it sees rows that RLS hides from the Data API. On a table with `force row level security` it sees every row only where `amplify_admin` is `BYPASSRLS`. On other backends the policies filter it there. Check with `select rolbypassrls from pg_roles where rolname = 'amplify_admin'`. Like `local db query`, it can't act as a user: test policies through the Data API ([Testing policies](backend-auth-policies.md#testing-policies)). The database log names every such session `amplify_admin`. The relay records each login as a `DbConnect` data event, never in Event history, and only for a trail whose data-event selector names the `AWS::AmplifyGen3::Branch` resource type.
- **`db connect` through the relay:** [Connecting with your AWS identity](backend-database-connect.md#connecting-with-your-aws-identity-db-connect).
- **Client:** `db query`, `connect`, `lint`, `inspect`, `report`, `backend seed` and `backend gen-types` run psql, and `db dump` runs pg_dump. `db token`, `db connect --print` and `db connect --service` run no client. Where the client comes from: [The PostgreSQL client](#the-postgresql-client).
- **Chosen tables:** `aws amplifygen3 db dump --env <env> --table <schema.table>` dumps only that table (repeatable, or a comma-separated list; each must match a table, or the dump fails; not with `--schema`, so qualify the table). With `--data-only` the file holds just those rows, ready to load into another environment with psql. The file holds the app's data: write it outside the repository, keep it on encrypted storage, and delete it once it is loaded or no longer needed. Owner ids don't carry over: each environment has its own users ([backend-deploy.md](backend-deploy.md)).
- `backend seed` runs the whole file in one transaction. Like `local backend seed` it is not recorded as a migration, so it can be re-run.
- **Writes are real.** `db query` and `backend seed` change the deployed data immediately, with no migration record. Get the user's go-ahead before writing to `production`, and put schema changes in migrations, not in `db query`. A table or function you create with `db query` answers `PGRST205` / `PGRST202` ("...in the schema cache") until the Data API reloads its schema: run `aws amplifygen3 db query "notify pgrst, 'reload schema'" --env <env>` after the DDL (on the local stack, `local db query`), and it is served within seconds. A migration reloads it on its own, through `deploy` or `local migration apply`.

## The PostgreSQL client

The cloud commands get their client one of two ways. A client named with `--psql` / `--pg-dump` or `AWS_AMPLIFY_PSQL_BIN` / `AWS_AMPLIFY_PG_DUMP_BIN` is always used, even while Docker runs. Otherwise the local backend image is.

| Option | When | What happens |
|---|---|---|
| The local backend image (the default) | Docker or Finch is running and no client is named | Nothing to install. The command runs the client in a one-shot container from the local backend image, which ships the client the deployed servers need and a trust store for their certificate. It uses the image `local run` recorded, when this machine verified it and still has it. Otherwise each command that needs it verifies and pulls the released image and prints `Pulling the local backend image...` to stderr: the first pull is a large download, and later ones reuse its layers |
| Your own client | No Docker or Finch, for example a machine that only runs the CLI against deployed backends | psql 16 or newer, and pg_dump 17 or newer for `db dump` (PostgreSQL 17 or newer covers both), named on the command or set once in the variable. A client that is only on `PATH` is not used, so an old or unrelated psql there is never picked up by accident |

In the image, `db query` and `backend seed` refuse a psql command that names a file on this machine (`\copy` to or from a file or program, `\i`/`\ir`, `\w`, `\o` or `\g` with a file; exit 252): read a file through stdin (`db query "\copy <table> from stdin csv" < <file>`), or name your own psql.

Prefer the image when Docker or Finch is available: it changes nothing on the user's machine. Installing a client does, so give the user the install line and wait for their go-ahead. Never download or unpack a client into a temporary directory to get past the check. The install lines:

- Amazon Linux 2023: `sudo dnf install postgresql17`, or `sudo dnf swap postgresql15 postgresql17` when an older one is installed.
- macOS: `brew install libpq`. The formula is keg-only, so name `$(brew --prefix libpq)/bin/psql`.
- Debian or Ubuntu: `postgresql-client-17` from the PostgreSQL apt repository.

With neither option, a command stops with `Docker is not running or not installed. The deployed database commands run psql in a container.` (exit 253), and its hint names `--psql`, as a failed pull of the image does. A named client below the minimum stops with `psql at <path> is version 15; need >= 16.` On Linux, the `finch` on `PATH` must run `sudo -E finch` ([backend-local-setup.md](backend-local-setup.md#prerequisites)). The connection verifies the server certificate (`sslmode=verify-full`).
