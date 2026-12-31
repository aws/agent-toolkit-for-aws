# The Backend Endpoint

One base URL serves `/rest`, `/auth` and `/health`: locally `local.endpoint` in `amplify.local.json`, deployed `AMPLIFY_BACKEND_URL` with `AMPLIFY_BACKEND_PUBLISHABLE_KEY`, both printed by `backend info -e <env>` (there is no `backend endpoint` command) and in `deployment get`. Read them; never hardcode or build the URL, and send the publishable key as `apikey` on every call.

One base URL serves everything. Locally it is printed by `local run` (`endpoint`, `http://localhost:3001` in a new project) and recorded in `amplify.local.json` → `local.endpoint`. Read it from there; do not hardcode it, because the port moves when it is taken. For a deployed backend, every deployment carries it as the env var `AMPLIFY_BACKEND_URL`, next to the publishable key `AMPLIFY_BACKEND_PUBLISHABLE_KEY` ([Calling a deployed backend](#calling-a-deployed-backend)).

| Path | Serves |
|---|---|
| `<endpoint>/rest/<table>` | Data API (PostgREST-compatible; unversioned, there is no `/rest/v1`) |
| `<endpoint>/auth/...` | Sign-up, sign-in, session → JWT |
| `<endpoint>/health` | Gateway health |

Every call sends the publishable key as `apikey`. Details and request examples: [backend-auth-data-api.md](backend-auth-data-api.md).

## Calling a deployed backend

A deployed app has three addresses, each on a host of its own. Read each one where this table says; never build one from another or from the app's name:

| Address | Read it from |
|---|---|
| The site (frontend) | the deploy's `Visit:` line, or `aws amplifygen3 app get --app <name> --output json` → `Environments[].url` |
| The backend (`/rest`, `/auth`, `/health`) | the live deployment's `AMPLIFY_BACKEND_URL`: `aws amplifygen3 backend info -e <env>` (`BackendUrl`, with `BackendUrlSource` `DEPLOYMENT`) or `deployment get` (below). `branch get`'s `Backend.Url` is the URL the next deployment gets, and can differ from the one the app calls |
| The branch's Postgres database | `aws amplifygen3 branch get --name <branch> --env <env> --output json` → `Backend.DatabaseConnection.Host` |

The site's host never serves the backend: a backend path under it, such as `<site>/_amplify/backend/rest/...`, goes to the site like any other path.

Each deployment of an app with a backend carries these environment variables; none is a secret, and no secret key is injected:

| Variable | Value | Client-safe? |
|---|---|---|
| `AMPLIFY_BACKEND_URL` | The base `https://` URL of the branch the deployment uses, on that branch's own host, which ends in `.backend.amplify.app`. `/rest` and `/auth` are under it, as locally | yes |
| `AMPLIFY_BACKEND_PUBLIC_URL` | The same URL | yes |
| `AMPLIFY_BACKEND_PUBLISHABLE_KEY` | The publishable key (a long JWT when deployed; `hpk_v1.local` locally), sent as `apikey` | yes |
| `AMPLIFY_APP_URL` | The environment's own `https://` origin (the site). A deployment in `production` or a custom environment has it; a `preview` deployment doesn't | yes |
| `AMPLIFY_BACKEND_BRANCH_ARN` | The branch's ARN (`.../environment/<env>/branch/<name>`, as `branch get` shows it), for server code that connects to Postgres directly (`@aws-amplifygen3/db-js` reads it by default: [Direct Postgres and ORMs](backend-database-orm.md)) | not secret; server-side use |
| `AMPLIFY_DATABASE_HOST`, `AMPLIFY_DATABASE_PORT`, `AMPLIFY_DATABASE_NAME` | The branch's Postgres relay connection, all three or none, set where the branch has a relay; `db-js` connects only through it, and throws without it | not secret; server-side use |

- Another app that calls this backend doesn't get them: there is no `backend` integration type, so the CLI can't connect one app to another app's backend. Give the second app this backend's URL and publishable key as its own variables, and list its origins in this backend's `trustedOrigins` for calls from its pages ([backend-available.md](backend-available.md)).
- Deployed code reads them from the environment (`process.env.AMPLIFY_BACKEND_URL`). To use them in browser code, pass them through your framework's public-env mechanism; the URL and the key are safe to expose. Use `AMPLIFY_BACKEND_URL` in app code for publishable-key and signed-in calls, with the SDK or `fetch`, and don't define your own variables with these names.
- A deployment keeps the values it was built with until the environment is deployed again.
- To see them from a terminal: `aws amplifygen3 deployment get --id <deployment-id> --output json` → `EnvironmentVariables` (a list of `{Key, Value, Type}`), each with its value, the key's included (`PLAINTEXT`). To call the deployed backend with curl, read both into the shell:

  ```bash
  E=preview   # without --id, deployment get reads the environment's active deployment
  API=$(aws amplifygen3 deployment get -e $E --query "EnvironmentVariables[?Key=='AMPLIFY_BACKEND_URL'].Value | [0]" --output text)
  KEY=$(aws amplifygen3 deployment get -e $E --query "EnvironmentVariables[?Key=='AMPLIFY_BACKEND_PUBLISHABLE_KEY'].Value | [0]" --output text)
  ```

- `aws amplifygen3 backend info -e <env>` prints the two values the environment's live deployment uses: its `AMPLIFY_BACKEND_URL`, and its publishable key (the one `backend publishable-key list` marks `[deployed]`; before the first deployment, the branch's only active key). With `--output json`: `AppName`, `EnvironmentName`, `BranchArn`, `BackendUrl`, `BackendUrlSource`, `PublishableKeyId`, `PublishableKey`. `BackendUrlSource` is `DEPLOYMENT` when `BackendUrl` is the deployment's `AMPLIFY_BACKEND_URL`, and `BRANCH` when no live deployment says, as before the first deployment: `BackendUrl` is then `branch get`'s `Backend.Url`. When it can't tell which key, `PublishableKey` is `null` and a warning on stderr says why. The text view labels its rows `URL:`, `Publishable key:` and `Key ID:`, and when it prints a key it ends with `Note: this is a live credential. Keep it out of logs and source control.`, as `publishable-key get` does; the JSON has no note.
- A dev server on the user's machine that calls a deployed backend (no Docker, or no local stack) reads both from the app's local env file: put `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY` in it (`.env.local` for Next.js), not only in the shell ([backend-local-setup.md](backend-local-setup.md)). `aws amplifygen3 backend info -e <env> --output json` gives both at once, as `BackendUrl` and `PublishableKey`.
- A branch's own host names no AWS region, so a `service_role` (SigV4-signed) call to it signs for `AWS_REGION` ([Calling as service_role](backend-auth-data-api.md#calling-as-service_role)). Access control doesn't gate the backend ([access-control.md](access-control.md#what-access-control-does-not-cover)).
