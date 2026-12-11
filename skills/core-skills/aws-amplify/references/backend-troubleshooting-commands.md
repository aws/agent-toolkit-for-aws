# Backend Troubleshooting: Local Command Errors and 401 Codes

The other local `kind`s (project config, `backend.auth`, migration files, seeds, confirmations, `local db`) and the local gateway's 401 codes. Send `apikey: hpk_v1.local` on every call; there is no local secret key.

## Error kinds from the local commands

| `kind` | Meaning | Fix |
|---|---|---|
| `nothing_to_run` | Neither `backend` nor `deploy` is active in `amplify.jsonc` | `local init --type fullstack` |
| `no_frontend` | `local run` booted the backend, but the `deploy` block is active and there is no `package.json` for the dev server | Add the web app (a `package.json` with a `dev` script), then `local run` again |
| `invalid_type` | `local init` with an unknown `--type` | `--type fullstack` (or `frontend-only`) |
| `invalid_config` | `amplify.jsonc` does not parse; from `local run`, also a trailing comma anywhere in it (`not valid JSONC`), a `backend` that is not an object, or a `backend.auth` of `null` | Fix the JSONC by hand; use `local init --type fullstack --app <name> --force` only with the user's go-ahead ([what it overwrites](backend-local-setup.md#local-init)) |
| `invalid_auth_config` | `amplify.jsonc` `backend.auth` breaks a rule of the auth config (the message names the key) | Fix `backend.auth` ([backend-auth-config.md](backend-auth-config.md)), or remove it to use defaults |
| `missing_client_secret` | A `${env:NAME}` has no value | Add `NAME=value` to `.secrets/client_secrets.env` |
| `naming_error` | A `*.sql` in `migrations/` is not `<14 digits>_<name>.sql` | Rename, or recreate with `local migration create --description` |
| `checksum_mismatch` | An applied migration was edited | Revert the edit to the text the local database applied ([Restore an applied migration](#restore-an-applied-migration)); put the change in a new migration. Local-only escape hatch: `local reset --yes` (wipes data, confirm first) |
| `http_<code>` on apply | The SQL in that migration failed | Earlier files stayed applied; nothing from the failing file did (each file is one transaction), except what a `COMMIT` in it committed, which the next `apply` reruns. Fix it and re-run `apply`. `extension "<name>" is not available` for a name on the extension allowlist is the local image, not the SQL ([backend-postgres-best-practices.md](backend-postgres-best-practices.md)) |
| `migration_failed` (`local run`, exit 255) | A migration failed as `local run` applied it, or a file in `migrations/` is one `apply` refuses; the message names the file and the Postgres error, and `data.migrations_error` the apply's own kind | The local backend is still running: fix the file, then `local migration apply` ([backend-troubleshooting-stack.md](backend-troubleshooting-stack.md)) |
| `seed_not_found` | No `seed.sql` | Create it or pass `--file` |
| `confirmation_required` (exit 252) | `reset`/`destroy` without `--yes` where they can't ask (stdout not a terminal, or `CI=true`) | Show the user the `message` (and, for `destroy`, `data.changes`), ask, then re-run with `--yes`: the `resolution` names the command |
| `image_too_old` | From `local run`: the image it would start is a release older than 1.1.0, the oldest this CLI starts (`Local backend image <version> is older than 1.1.0, ...`): `--image-version` or `AWS_AMPLIFY_LOCAL_IMAGE_VERSION` pins one, or an offline run's cached copy is one | Drop the pin to run the current release, or pin 1.1.0 or later. With no pin, don't retry: report it as a product issue ([troubleshooting.md](troubleshooting.md#reporting-issues)) |
| `multiple_result_sets` | `db query`'s SQL returned several result sets in JSON mode (`--output`, `--query`, or a local command's stdout piped) | `--all-results`, or a terminal's table |
| `duplicate_columns` | In JSON mode, two columns of `db query`'s result have the same name: JSON rows are objects keyed by column | Give each column its own name (`select a.id as a_id, b.id as b_id`), or a terminal's table |
| `interactive_only` | `local db connect` from a script | Run the SQL with `local db query "<sql>"` (no host `psql` needed); `local db token` is for the user's own client |
| exit 252 `argument --output: Found invalid choice` | `--out` on `gen-types` / `db dump` is parsed as the global `--output` | Use `--output-file <path>` |

## Restore an applied migration

A `checksum_mismatch` file goes back byte for byte to the text the local database applied, which `amplify.migrations` keeps in `ddl`. Save that text first: `applied=$(mktemp)`, then `aws amplifygen3 local db query "select ddl from amplify.migrations where migration_id = '<id>'" --output json | jq -e -j '.[0].ddl' > "$applied"` (`-e` fails when no row has that id; `-j`, not `-r`, which adds a newline the applied text lacks). Put each change your file has that it lacks (a column, a constraint) in a new migration, then `cp "$applied" migrations/<id>.sql` and `local migration apply`.

## 401 codes from the local gateway

A refused local request answers 401 with a JSON `code`, a `message` and often a `hint`:

| `code` | Meaning | Fix |
|---|---|---|
| `invalid_credential` ("No apikey was sent. ...", or "The apikey is not a valid key for this backend.") | No `apikey` (a bearer alone included) or a blank one gets the first message; an `apikey` other than `hpk_v1.local` (also on a signed request), or a repeated one (unsigned), the second. As on a deployed backend, only health, OIDC discovery and keys (`/auth/health`, `/auth/jwks`), a CORS preflight, and the emailed-link and OAuth-callback routes take no key | Send `apikey: hpk_v1.local` on every call, or use the SDK; a SigV4-signed request needs no `apikey` |
| `LOCAL_SECRET_KEY_REMOVED` | The request sent `apikey: hsk_v1.local`; there is no local secret key | service_role is a SigV4-signed request: `createServerAdmin`, or `createClient` with `awsCredentialsProvider` (the SDK signs locally with placeholder credentials) |
| `invalid_credential` ("bearer token not accepted") | A bearer the local auth server rejects, sent with `hpk_v1.local` | Sign in again |

A deployed backend refuses every bad credential with 401 `{"code": "invalid_credential", ...}`, and the message names only which credential it refused: "The apikey is not a valid key for this backend.", "The bearer token is not valid for this backend.", "The request signature is not valid for this backend." or "The AWS Sign-In access token is not valid for this backend." It never says why (expired, revoked, another backend's), so check that the key and URL come from the same environment, and sign in again for a bearer.
