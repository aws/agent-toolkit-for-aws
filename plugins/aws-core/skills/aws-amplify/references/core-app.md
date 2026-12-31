# Apps, amplify.jsonc and Deployments

`create --name`, then `app list` and `app get|edit|delete --app <name>`: never a bare name, and `--name` names the app only on `create`. Destructive commands need the user's go-ahead and `--yes`. `amplify.jsonc` holds build settings, routes and the backend block, never env vars, and `deploy.exclude_files` is not read.

Environments, deployments and custom domains belong to an app; integrations belong to the account and are connected to an app's environments. An app, the top-level resource in Amplify Gen 3, is scoped to your AWS account and represents a single web application with a unique name and a default production domain (`<app-name>.amplify.app`).

You configure an app with an `amplify.jsonc` file in its directory: the repository root, or the app's subdirectory in a monorepo (`--filter`).

```bash
# Create an app in your AWS account
aws amplifygen3 create --name my-app
```

## App commands

```bash
# View app overview (resolves the app from amplify.jsonc / current directory)
aws amplifygen3 app get

# View a specific app by name
aws amplifygen3 app get --app my-app        # -a is the short form

# List all apps in account
aws amplifygen3 app list

# Edit app settings
aws amplifygen3 app edit --install-command "npm ci" --build-command "npm run build"

# Set build output directory
aws amplifygen3 app edit --output-dir "dist"

# Monorepo: app lives in a subdirectory (`deploy --filter apps/web` sets it only for a new app; on an existing app another root is refused before upload)
aws amplifygen3 app edit --root-dir "apps/web"

# Delete an app (after the user confirms)
aws amplifygen3 app delete --app my-app --yes
```

`--build-command`, `--install-command` and `--output-dir` can't be cleared: `""` or spaces fail with `--<flag> cannot be empty.` (exit 252) and change nothing. `--root-dir ""` clears the root directory. `--backend add` adds a backend ([backend-add.md](backend-add.md)).

`app delete` removes the app's environments, their deployments, each environment's IAM role if the CLI created it (the console's, one set with `env edit --role-arn` and the CLI role it replaced are kept; a role it cannot delete is a warning, and the app is still deleted), and its backend. The backend's databases go with their automated backups and no final snapshot: no backup is left to restore. It leaves the app's integrations and its CloudWatch log groups (`/aws/amplifygen3/<app>/…`). `aws amplifygen3 integration list` (no `--app`) lists all the account's integrations, with the apps each is connected to; run it before `app delete` to see which ones the app uses. If the user wants those gone too, name each one and wait for their go-ahead, then delete each integration with `aws amplifygen3 integration delete --name <name> --yes` (the bucket, cluster or other resource behind it is never deleted) and each log group with `aws logs delete-log-group --log-group-name <name>`.

Destructive commands (`app delete`, `env delete`, `domain remove`, `integration delete`, `network delete`) prompt for confirmation. Run them only after the user confirms, with `--yes` (`-y`), which skips the prompt; with `CI=true` and no `--yes` they exit 252. `access-control disable` does not prompt and makes every deployment in that environment public: confirm it with the user too.

Selecting an app by name: every command that acts on an app (`app get`/`edit`/`delete`, `deploy`, `deployment`, `rollback`, `env`, `var`, `logs`, `logs-config`, `domain`, `access-control`, `cache`, `backend`, `db`, `migration`, `integration connect`/`disconnect`, `network connect`/`disconnect`) takes `--app` (short: `-a`), never a bare name. `--name` names the app only on `create`; elsewhere it names the environment (`env create`), network, integration or backend branch (`branch get`/`delete`) the command acts on; a publishable key takes `--id`. `integration list` takes neither. With no selector, the app name resolves from `amplify.jsonc`, `package.json`, then the directory name, all in the current directory (parent directories are not searched): from a subfolder, pass `--app`. `aws amplifygen3 app get --name <name>` fails with `ParamValidation: Unknown options`, and so does `aws amplifygen3 app get <name>`: use `--app`.

Name an app with lowercase letters, digits and hyphens, at most 40 characters (`create` also accepts `.` and `_`, so keep a name the user gives with them). No command renames an app (a new name is a new app), and the name is the `<app>` in its `amplify.app` URLs: before `create`, confirm the name the user wants in their URL. `create` (and a `deploy` that creates the app) refuses, before creating anything, a name that isn't 1-40 lowercase letters, digits, `.`, `_` or `-` starting with a letter or digit (exit 252, `App name "MyApp" is invalid: ...`); its `Hint:` suggests one.

## amplify.jsonc

`amplify.jsonc` defines the app's build settings, routes (rewrites and redirects) and, for an app with a backend, its `backend` settings, and is version-controlled with your code.

```jsonc
{
  "name": "my-app",
  "deploy": {
    "install": "npm ci",
    "build": "npm run build",
    "output_directory": ".amplify"
  },
  "routes": {
    "/old-pricing": { "to": "/pricing", "status": 308 }
  },
  "env": {
    "preview": {},
    "production": {}
  }
}
```

The `env` block holds per-environment `routes` and `backend` blocks, **not** environment variables or secrets ([core-var.md](core-var.md)) or integrations (`aws amplifygen3 integration connect`).

The file is JSONC (JSON with comments). At deploy time, a non-empty `amplify.jsonc` value overrides the one `aws amplifygen3 app edit` stored.

### Key fields

| Field | Description |
|-------|-------------|
| `name` | App name — must match the Amplify Gen 3 app |
| `deploy.install` | Dependency install command (e.g., `npm ci`) |
| `deploy.build` | Build command (e.g., `npm run build`) |
| `deploy.output_directory` | Framework-specific output directory |
| `deploy.exclude_files` | **Not read**, with no warning: exclude paths with a `.amplifyignore` file at the app root (`.gitignore` patterns, `!` re-includes) |
| `routes`, `spa_fallback` | Rewrites, redirects and a single-page app's fallback file: [Routes](core-routes.md) |
| `cache_key` | Cookies in the edge cache key: [isr-cache.md](isr-cache.md#what-the-edge-caches) |
| `backend` | The backend's `auth` (sign-in) and `database` settings: [backend-auth-config.md](backend-auth-config.md), [backend-deploy.md](backend-deploy.md) |
| `env.<name>` | Per-environment `routes` and `backend` |

Output directories per framework and the `.amplify/` build directory: [getting-started.md](getting-started.md) "Framework Adapters".

## Deployments

Every `aws amplifygen3 deploy` produces a new deployment: an immutable snapshot of your code with its own unique URL. The deployment an environment serves is its **leader** (the active deployment), and the environment's stable **leader URL** always points to it.

URL shapes for each environment and deployment: [domains.md](domains.md) "The default `amplify.app` domain". Take the actual URL from CLI output; don't build it.

By default a successful deployment auto-promotes to leader. Deploy commands, promotion and rollback: [deploy](deployment-deploy.md), [rollback](deployment-rollback.md).

A deployment's own URL keeps serving it after newer ones go live, until the deployment ages out: an environment keeps at least its 50 newest succeeded deployments, and one that an environment, branch or pull-request URL still points at is never expired. `aws amplifygen3 deployment disable --id <id> -e <env>` removes the branch or pull-request preview URLs that point at a non-active deployment, not the deployment's own URL. To keep old deployment URLs private, use access control with `--scope non-active` ([access-control.md](access-control.md#scope)).
