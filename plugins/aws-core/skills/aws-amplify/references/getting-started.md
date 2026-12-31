# Getting Started with Amplify Gen 3

Most first deploys need only this. `aws amplifygen3 app list` checks the credentials. With no `amplify.jsonc`, `aws amplifygen3 create` detects the framework and writes it; keep an existing one. Check `next` in `package.json`: the Next.js adapter builds 15.5.15 and later 15.x releases and 16.0 and later (16.0 and 16.1 with a warning to upgrade to 16.2 or later); below 15.5.15 the build fails ([Framework Adapters](#framework-adapters)). Before a project's first deploy, `aws amplifygen3 app get --app <name>` shows whether that name is already an app this project didn't create ([Option C](#option-c-clone-a-teammates-amplify-gen-3-app)). Then `aws amplifygen3 deploy` deploys to `preview` (`-e production` only when the user names it, after they confirm), waits, and prints the URL to give the user; its own output is the check ([deployment-deploy.md](deployment-deploy.md)).

## Contents

- [Prerequisites](#prerequisites)
- [Step 1: Verify AWS credentials](#step-1-verify-aws-credentials)
- [Step 2: Create your first app](#step-2-create-your-first-app)
- [Step 3: Deploy](#step-3-deploy)
- [Step 4 (optional): Deploy automatically from git](#step-4-optional-deploy-automatically-from-git)
- [Framework Adapters](#framework-adapters)

## Prerequisites

- **Node.js 22 or later** (22.12 or later for an app with a backend: the backend client SDK needs it) — for the framework tooling on your machine. The build itself runs on Node.js 24, whatever the local version.
- **npm** — Comes with Node.js. Used to install framework adapters and dependencies.
- **AWS CLI v2, the latest version** — `aws amplifygen3` is part of the AWS CLI. Install or update it from https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html (the Linux and macOS installers need `sudo`, so ask the user first). When `aws amplifygen3` or one of its subcommands answers `invalid choice`, the AWS CLI is older than the command: update it to the latest version and run the command again.
- **Usage data** — The CLI sends anonymous usage data by default: command name, duration, exit status, the Amplify API operations called, CLI, Python and OS versions, region, a random installation ID, and which CI system it runs in, if any. It sends no project files, arguments or credentials, and says so once, on stderr, the first time it runs. `aws amplifygen3 telemetry disable` turns it off for this user (`telemetry enable` turns it back on). `AWS_AMPLIFY_TELEMETRY=0` (`false`, `no` and `off` work too) turns it off for one shell and overrides the setting; `"telemetry_enabled": false` in `~/.aws/amplify/telemetry.json` also works.
- **Other AWS CLI commands** — The same AWS CLI runs `aws login`, `aws sts get-caller-identity`, and the password command `db connect --print` and `--service` give (`aws signin create-oauth2-token-with-iam`).
- **PostgreSQL client** — Not needed while Docker or Finch runs: the database commands run it in a container. On a machine without either, see [backend-database-cloud.md](backend-database-cloud.md#the-postgresql-client).
- **AWS credentials** — An active IAM identity. Use `aws login` or your team's credential mechanism. The CLI calls the service in one region: `--region`, else `AWS_REGION` / `AWS_DEFAULT_REGION`, else your profile's region. In a region where Amplify is not offered, a command fails with `Amplify is not available in the <region> Region.` (exit `244`, which a retry does not fix): pass `--region` with one where it is. An app lives in the region it was created in, so from any other region `app list` shows none of it and `--app <name>` answers `App with name '<name>' not found`: check the region before concluding the app is gone.

## Step 1: Verify AWS credentials

```bash
aws amplifygen3 app list
```

`aws amplifygen3` checks the credentials itself, with no separate sign-in step first; it lists the account's apps (`No apps found in this account and region.` in a new account). With no credentials it fails with `AWS credentials not found. Configure credentials and try again.` and exit code 253. `aws sts get-caller-identity` also shows which account and identity those credentials are. If the check reports missing, invalid or expired credentials, authenticate:

```bash
aws login
```

## Step 2: Create your first app

### Option A: New app from scratch

```bash
# Create a Next.js app
npx create-next-app@latest my-app
cd my-app

# Initialize Amplify Gen 3 — detects framework, generates amplify.jsonc
aws amplifygen3 create --name my-app
```

### Option B: Add Amplify Gen 3 to an existing app

From your existing app directory:

```bash
aws amplifygen3 create --name my-existing-app
```

### Option C: Clone a teammate's Amplify Gen 3 app

When you clone a repo that already has an `amplify.jsonc` and the app is not in your account yet, confirm the repository URL with the user before cloning, run none of its scripts before they have seen them (Critical Rule 3), and run `aws amplifygen3 create` to bootstrap it there:

```bash
git clone <repo-url>
cd <app>
aws amplifygen3 create
# CLI reads amplify.jsonc, creates the app in your account
```

If the app already exists in this account and region and is this project's (a teammate created it from this repository; ask the user if unsure), skip `create` and `deploy` directly: `create` answers `App '<name>' already exists. Choose a different name with --name.` (exit 248), and a new name makes a second app. `deploy` doesn't check whose it is: when `amplify.jsonc` names an app that exists, it deploys to it, with its backend and users, and prints `App "<name>" not found in account <id>; creating it...` only for a new one. So before a project's first deploy, run `aws amplifygen3 app get --app <name>`: if it shows an app this project didn't create (an older `created` date, a backend or environments you didn't make), tell the user what it holds and ask whether to deploy to it or set another `name` in `amplify.jsonc`, because a deploy would replace its site and run migrations on its database.

## Step 3: Deploy

```bash
aws amplifygen3 deploy
```

This uploads your source code, builds server-side and prints the preview URL. The build service runs `deploy.install` and `deploy.build` from `amplify.jsonc`, so nothing in them has to run on your machine first: a local `npm run build` is an optional check, and the Next.js adapter (`npx @aws-amplifygen3/adapter-nextjs`) needs no local install or run. Wait behavior, `--logs` and production deploys: see [deployment-deploy.md](deployment-deploy.md).

## Step 4 (optional): Deploy automatically from git

If your code is in GitHub or GitLab, connect the repository:

```bash
aws amplifygen3 app edit --git . --git-branch main
```

Connecting also sets which branches deploy: production deploys pushes to `main`, and preview deploys pushes to every other branch and, when it tracked no branch before, builds their pull requests too, so each new commit on an open PR deploys twice there until one trigger is off ([pull-request-deployments.md](pull-request-deployments.md#push-and-pr-triggers-on-one-environment)). The output lists both under `✓ Environment branches updated:`. You can connect at creation time instead (`aws amplifygen3 create --name my-app --git .`), which sets up the same tracking. To deploy other branches, change an environment with `aws amplifygen3 env edit --git-branch`. Details and errors: see [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking"; PR builds: [pull-request-deployments.md](pull-request-deployments.md).

## Framework Adapters

**Check `next` in `package.json` before the first deploy.** The Next.js adapter builds 15.5.15 and later 15.x releases, and 16.0 and later. Below 15.5.15 the build fails with `Next.js <version> is below the supported range (>=15.5.15 <16 || >=16.2.0). Upgrade Next.js.` (`BUILD_FAILED`): run `npm install next@15` (it accepts React 18 and 19), `npm run build`, then deploy. 16.0 and 16.1 build with a warning to upgrade to 16.2 or later. Below 16.2, middleware compiled for the Node.js runtime (a `proxy.ts`, or `runtime: "nodejs"` in `middleware.ts`) fails the build with `Node.js-runtime middleware is not supported by the OpenNext build path`: upgrade to 16.2 or later, or rename `proxy.ts` to `middleware.ts` and export `middleware`.

**Newer `create-next-app` releases turn on Partial Prerendering** (`cacheComponents: true` and `partialPrefetching: true` in `next.config.ts`). The app deploys and works: a Partial Prerender page (`◐` in the `next build` output) renders in full on the server for each request, with current data, instead of being served from its prerendered shell, and fully static pages stay static. To keep such pages prerendered, scaffold with `--no-cache-components`. With `cacheComponents` on, remove route segment config such as `export const dynamic = 'force-dynamic'`: `next build` refuses it (`Route segment config ... is not compatible with nextConfig.cacheComponents`). A route that reads the request or calls the backend already renders per request.

`aws amplifygen3 create` detects your framework and writes `deploy.install`, `deploy.build`, and `deploy.output_directory` to `amplify.jsonc` when the file has no `deploy` block. An existing `deploy` block stays as it is in the file, and a setting it leaves out is detected for the app's folder (`--filter`, else its `root_directory`) and sent with it. A project with a `backend` block and no `deploy` block is refused before anything is created (`... every app needs a web frontend, so nothing was created or deployed.`): every app needs a web frontend ([backend-start.md](backend-start.md#choosing-the-app-shape)). For Nuxt, Astro and SvelteKit, `create` offers to install the adapter package (`[Y/n]`). A shell with no input to answer it, such as an agent's, declines, and so does `CI=true`: pass `--yes` to accept. After the install it prints the step left, `One step left to finish the <framework> adapter setup.`. Declined, it prints both steps under `Before you deploy, set up the <framework> adapter.`: install the package, then add it to the framework config, as in the table below. `create` never edits the framework config. A `deploy` with no `deploy` block in `amplify.jsonc` makes the same offer (`--allow-install` accepts it).

**A plain HTML site** (an `index.html` at the project root or in `public/`, and no `package.json`) has nothing to build. `create` writes no `deploy` block and prints the CLI's own instruction: `This directory has an index.html and no package.json, so there is nothing to build.`, put the files the site serves in a folder of their own (`public/`) and run `aws amplifygen3 deploy --prebuilt public` (`Only that folder is published, not the rest of the project.`). `local init` names the same command in its next steps. A plain `deploy` there refuses with that message and `Nothing was deployed.`, unless `amplify.jsonc` has a `deploy` block or the app already stores a build. With a backend, `local init --type fullstack` writes a `deploy` block whose install and build do nothing and whose output is `public/` (`"install": "true"`, `"build": "true"`, `"output_directory": "public"`).

| Framework | Adapter | How it is wired | output_directory |
|---|---|---|---|
| Next.js 15.5.15+ on 15, or 16.0+ | `@aws-amplifygen3/adapter-nextjs` | It is the build command: `create` sets `deploy.build` to `npx @aws-amplifygen3/adapter-nextjs`. Nothing to install, nothing in `next.config` | `.amplify` |
| Nuxt 3 or 4 | `@aws-amplifygen3/adapter-nuxt` | `npm install -D @aws-amplifygen3/adapter-nuxt`, then `nitro: { preset: '@aws-amplifygen3/adapter-nuxt/nitro.config' }` in `nuxt.config.ts`. With `@nuxt/image`, also add `modules: ['@aws-amplifygen3/adapter-nuxt/module']`, which points it at Amplify's image optimizer (the preset alone does not) | `.amplify` |
| Astro 5+ | `@aws-amplifygen3/adapter-astro` | `npm install @aws-amplifygen3/adapter-astro`, then `adapter: amplify()` (`import amplify from '@aws-amplifygen3/adapter-astro'`) in `astro.config` | `.amplify` |
| SvelteKit 2 or 3 | `@aws-amplifygen3/adapter-sveltekit` | `npm install -D @aws-amplifygen3/adapter-sveltekit` (0.1.9 or later on SvelteKit 3), then `import adapter from '@aws-amplifygen3/adapter-sveltekit'` in place of the current adapter. SvelteKit 3, which `npx sv create` makes, has no `svelte.config`: pass the adapter to the Vite plugin, `plugins: [sveltekit({ adapter: adapter() })]` in `vite.config`. SvelteKit 2: `kit: { adapter: adapter() }` in `svelte.config` | `.amplify` |
| Node.js (an API, or a static site plus an API) | `@aws-amplifygen3/adapter-nodejs` | Runs a Node.js HTTP server (Express, Fastify, Koa, Hono through `@hono/node-server`) that starts listening on `process.env.HOST` and `process.env.PORT` when its entrypoint loads. `create` doesn't detect a Node.js server: with `vite` in `package.json` it writes Vite's static block (`dist`). Set `deploy.build` to `npx @aws-amplifygen3/adapter-nodejs build --entrypoint <server-entrypoint>`. For a static site plus an API, add `--route /api --static-dir dist`: requests under `/api` (the prefix is kept) go to the server, and the rest are served from `dist`. The adapter runs the project's own `build` script first, unless that script started it (`"build": "tsc && adapter-nodejs build ..."`, 0.1.10 and later) | `.amplify` |
| A static export: Next.js with `output: 'export'`, Nuxt with `ssr: false` and a `generate` script, Astro with no adapter and no page rendered on demand, SvelteKit with `@sveltejs/adapter-static` | none | `create` and `local init` detect it, offer no adapter and set `deploy.build` to the framework's own build (`npm run build`; Nuxt `npm run generate`). A setting the CLI can't read, such as one computed in code, keeps the adapter build | Next.js `out` (or `distDir`), Nuxt `.output/public`, Astro `dist` (or `outDir`), SvelteKit `build` (or the adapter's `pages`) |
| Vite | none | — | `dist` |
| Remix | none | — | `build/client` (Remix 1: `public`) |

The adapters write packaged build artifacts to a local `.amplify/` directory, including `.amplify/deployment-manifest.json` (the routes and compute the adapter derives from the framework build). It is generated build output, safe to delete, **not** app state: the app name, region and other state live server-side and are fetched at command time. `create` and `local init` add `/.amplify/` to the `.gitignore` beside `amplify.jsonc` when `deploy.output_directory` is `.amplify`, and leave alone a `.gitignore` that already lists or un-ignores the folder. If you set `output_directory` to `.amplify` later yourself, add `/.amplify/` to `.gitignore`.

### When `.amplify` is missing

If your first deploy fails with `build output directory does not exist: <path>/.amplify`, the adapter did not run:

- **Next.js:** check that `deploy.build` in `amplify.jsonc` is `npx @aws-amplifygen3/adapter-nextjs` (or the `pnpm dlx` / `yarn dlx` / `bunx` form). Keep `package.json`'s `build` script as `next build` — the adapter runs that script itself, and a script that calls the adapter again is replaced, with a warning, by a bare `next build`, which drops the script's other steps. Do not change `output_directory` to `.next`.
- **Nuxt, Astro, SvelteKit:** wire the adapter as shown in the table above, and keep `deploy.output_directory` at `.amplify`.
- **A static export** needs no adapter: `deploy.output_directory` is the folder its framework writes (table above).

Run the same build command locally (`npx @aws-amplifygen3/adapter-nextjs` for Next.js, `npm run build` for the others), confirm `.amplify/` appears, then redeploy with `aws amplifygen3 deploy`.
