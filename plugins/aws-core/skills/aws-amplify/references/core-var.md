# Environment Variables & Secrets

Variables and secrets are set with the CLI, never in `amplify.jsonc`, and take effect on the next deployment. Pipe a secret on stdin to `var set <KEY> --secret`; a `var set` without `--secret` stores plaintext; only `var set`, `var unset`, `var upload`, `integration connect` and `access-control enable`/`disable`/`edit` take a repeated `-e`.

Environment variables and secrets are managed with the CLI's `var` commands — **not** through `amplify.jsonc` (which is source-controlled and not read server-side for env vars). They take effect on the next deployment, so redeploy after `var set`. `.env.local` is not deployed when it is gitignored, as it usually is (the upload leaves out ignored files): a variable that works locally from it is missing in the cloud until `var set <KEY> <value> -e <env>` sets it. An existing deployment keeps the values it was deployed with, and keeps serving them at its own URL ([deployment-rollback.md](deployment-rollback.md#a-broken-build-at-its-own-url)).

```bash
# Set a variable
aws amplifygen3 var set NODE_ENV production

# Set a secret: pipe the value on stdin (one trailing newline is dropped). Without a pipe the CLI asks
# with a hidden prompt at a terminal, and an agent or CI shell fails: "A value is required for variable
# 'DB_PASSWORD'" with no terminal, "Cannot prompt for the value of DB_PASSWORD in CI mode" on one.
printf %s "$DB_PASSWORD" | aws amplifygen3 var set DB_PASSWORD --secret

# Set the same variable across multiple environments
aws amplifygen3 var set FEATURE_FLAG true -e preview -e production

# Get a variable
aws amplifygen3 var get NODE_ENV

# List variables; --all adds the keys connected integrations provide, each marked "# integration: <name>"
aws amplifygen3 var list --all -e production

# Upload from a .env file; --secrets names the keys to store as secrets ("" stores every key as plain text: only
# for a file with no secret in it), else the CLI prompts
aws amplifygen3 var upload .env.settings --secrets ""

# Upload, marking some keys as secrets
aws amplifygen3 var upload .env --secrets API_KEY,STRIPE_SECRET -e staging

# Download to local file
aws amplifygen3 var download .env.local

# Remove a variable
aws amplifygen3 var unset OLD_KEY -e production
```

A name starts with a letter and holds only letters, digits and `_`, up to 128 characters. An environment's names and values together can be up to 4 KB; at deploy time the variables its connected integrations provide count too, and a deployment over it fails (`Total size of merged environment variables ...`).

Environment variables are available in your application through `process.env`. Server code also gets `AMPLIFY_APP_NAME`, `AMPLIFY_ENVIRONMENT_NAME` and `AMPLIFY_DEPLOYMENT_ID`; a variable of yours with one of those names is replaced. Browser code gets a variable only if the framework inlines it at build time (`NEXT_PUBLIC_`, `VITE_`, `PUBLIC_`, or a Vite `define`), so its value is fixed per deployment. `var download` writes secrets with empty values, and `var upload` refuses a file with an empty value (exit 252), so fill in each secret before uploading a downloaded file again. Keys that integrations provide are skipped on upload. To change a value, `var set` the key again (there is no `var edit`); a secret stays a secret only if that `var set` passes `--secret` again, otherwise the new value is stored as plaintext. `var upload` reads one `KEY=value` per line in UTF-8, values optionally in quotes, a shell `export` prefix accepted: a byte-order mark or a value spread over several lines fails the whole file. Write a multi-line value (a PEM key) in double quotes with `\n` escapes.

Where a secret goes: an API key, password or token the app reads at runtime, including one a third-party service issued → `var set <KEY> --secret` in each environment, with no mode change; it takes effect on the next deployment. A secret that `backend.auth` references as `${env:NAME}` (a sign-in provider's client secret, the SMTP username and password) also takes `--scope BACKEND`, so only the backend gets it: `printf %s "$VALUE" | aws amplifygen3 var set NAME --secret --scope BACKEND --env <env>` ([backend-auth-config.md](backend-auth-config.md)). Without `--scope`, a new variable gets scope `ALL` (the build and the runtime), and the deploy refuses a `backend.auth` reference to it. `var set` warns when it stores such a variable with scope `ALL`; set it again with `--secret --scope BACKEND` to move it, since a `var set` without `--scope` keeps the scope a variable has. Never give a secret a `NEXT_PUBLIC_`, `VITE_` or `PUBLIC_` name: those are inlined into browser code. A custom integration can hold a third-party service's variables instead, to reuse them across apps and environments; connecting one needs the environment in `full` role-permissions mode, so get the user's go-ahead ([integration-custom.md](integration-custom.md)).

**A secret is read only in server code.** In browser code it is `undefined`, so a call made with it fails (a `401` from the service). Never fix that by renaming it to a public prefix (`NEXT_PUBLIC_*`, `VITE_*`, `PUBLIC_*`) or inlining the value: the build puts it in the JavaScript every visitor downloads. Call the service from server code (a server component, a route handler, a server load function) and send the browser only the result.

## Multi-environment targeting

Only these commands accept `-e`/`--env` repeated to target several environments in one call:

- `aws amplifygen3 var set`, `var unset`; `var upload` reads every environment before it writes any, so one it can't read stops it before anything changes
- `aws amplifygen3 integration connect`
- `aws amplifygen3 access-control enable`, `disable`, `edit`

`var unset` and `var upload` print a result line per environment and exit 0 only when every one succeeds. Every other command, `env edit` included, takes a single environment; when `-e` is repeated on one of them, only the last value is used.
