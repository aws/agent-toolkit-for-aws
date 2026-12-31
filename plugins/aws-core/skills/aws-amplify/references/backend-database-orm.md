# Direct Postgres and ORMs

Server code and ORMs connect through `@aws-amplifygen3/db-js` (`createDatabaseConnector`, `pgConfig()`), which RLS doesn't filter. Put ORM-generated SQL in a file `local migration create` makes; never let the ORM apply schema, and never put a `DATABASE_URL` in `.env` for app code.

Server code that queries Postgres itself (`pg`, postgres.js, or an ORM on them) connects to a deployed backend and to the local stack through `@aws-amplifygen3/db-js`, which `local init --type fullstack` installs:

```ts
import pg from "pg"
import { createDatabaseConnector } from "@aws-amplifygen3/db-js"

const db = createDatabaseConnector()
const pool = new pg.Pool(await db.pgConfig())   // postgres.js: db.postgresJsOptions()
```

- **ORMs wrap that pool or its config:** Drizzle `drizzle({ client: pool })` from `drizzle-orm/node-postgres` (on postgres.js, `drizzle({ client: postgres(await db.postgresJsOptions()) })` from `drizzle-orm/postgres-js`); Kysely `new Kysely<Database>({ dialect: new PostgresDialect({ pool }) })`; TypeORM `new DataSource({ type: "postgres", ... })` with `pgConfig()`'s values under its own names (`username: config.user`, `host`, `port`, `database`, `password`, `ssl`). Prisma works only through `@prisma/adapter-pg`: `new PrismaClient({ adapter: new PrismaPg(await db.pgConfig()) })`, since a URL would hold a token that expires. `pgConfig()` returns a promise: where a module can't use top-level `await`, create the client inside an async function.
- **Row level security does not filter it.** It logs in as the admin role `amplify_admin`, which owns the tables. Keep it in server code, and check there which rows the caller may see.
- **Under `local run`** the same code reaches the local stack: db-js reads `AMPLIFY_BACKEND_URL`, which `local run` sets for the dev server, and for a `localhost` URL asks the stack for its connection (`amplify_admin`, no TLS). A script started outside `local run` passes `createDatabaseConnector({ backendUrl: "http://localhost:3001" })` (the `local.endpoint` in `amplify.local.json`). A local image too old to have that route throws `LocalBackendOutdated` ("... has no database connection route"): run `aws amplifygen3 local run --rebuild`.
- **Deployed**, db-js reads `AMPLIFY_BACKEND_BRANCH_ARN`, which each deployment carries ([Calling a deployed backend](backend-endpoint.md#calling-a-deployed-backend)). It connects through the branch's Postgres relay, from the connection the deployment also sets (`AMPLIFY_DATABASE_HOST`, `AMPLIFY_DATABASE_PORT`, `AMPLIFY_DATABASE_NAME`), with an AWS Sign-In token; there is no direct connection, so without those three `createDatabaseConnector()` throws. Check a query on a `preview` deployment before the app relies on it.
- **Tools** (`drizzle-kit pull`, Prisma 7's `prisma db pull`) get a `DATABASE_URL` for one command, which their config reads. `--output text --query` picks it (local: `data.uri`; cloud: `uri`), and a command-prefix assignment exports it for that one command:

  ```bash
  DATABASE_URL=$(aws amplifygen3 local db token --output text --query data.uri) npx drizzle-kit pull
  ```

  A deployed backend's `uri` (`db token --output text --query uri`) ends in `?sslmode=verify-full&sslrootcert=system`, and its password expires within an hour. libpq 16+ tools read it. node-postgres (`pg`, the driver drizzle-kit uses when it is installed) reads `sslrootcert` as a file name and fails with `ENOENT: no such file or directory, open 'system'`: give `pg` the separate fields instead, `new Client({ host, port, user, password: token, database, ssl: true })` from `db token --output json`.

  Never put a `DATABASE_URL` in `.env` or `.env.local` for app code: a deployment has none. For `psql`, use `local db connect` or `db connect`, which set the login and TLS. For another libpq tool on a branch with a relay, `db connect --service <name>` saves the connection.
- **Schema changes go in `migrations/`** ([backend-migrations-create.md](backend-migrations-create.md)). The ORM may write the SQL: `drizzle-kit generate`, or Prisma 7's `prisma migrate diff --script`. Put that SQL in a file `local migration create` makes, since the CLI accepts only `<14-digit timestamp>_<name>.sql` names in `migrations/` (a drizzle-kit `0000_<name>.sql` there fails with `naming_error`). Prisma 7 diffs against the database with `--from-config-datasource` (the datasource in `prisma.config.ts`): `--from-migrations` needs a shadow database, which `amplify_admin` can't create. Prisma 8 has no `migrate diff` or `db pull`.
- **Never let the ORM apply schema:** `drizzle-kit push` or `migrate`, `prisma migrate dev`, `prisma db push`, Prisma 8's `prisma db init`, `db update` and `db migrate`, TypeORM `synchronize`. They change the local database directly, and that schema never deploys.
