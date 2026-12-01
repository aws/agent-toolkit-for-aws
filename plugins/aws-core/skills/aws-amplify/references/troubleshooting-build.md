# Build Failures, Blank Pages and 404s After a Deploy

A deployment whose build fails, or one that succeeds and then serves a blank page, a file that answers 404 on some pages, or a 404 on a single-page app's deep link. For a failed build, read the deployment's `Reason` (cut at 1000 characters), then its whole build log, and reproduce it with `npm run build` locally after checking that `amplify.jsonc` `deploy.install`, `deploy.build` and `deploy.output_directory` match the project: the build runs on Node.js 24 (Linux, arm64) with no C/C++ compiler, and uploads the working tree without the `.gitignore` and `.amplifyignore` paths. A blank page usually means a `deploy.output_directory` that does not match what the build writes; files are served by their exact path, case included, so a reference that differs only in case 404s; and a single-page app's deep link needs `"spa_fallback": "/index.html"` in `amplify.jsonc`.

## Build Failures

A build configured by `amplify.yml` is an Amplify Hosting (Gen 2) build: use [gen2-hosting.md](gen2-hosting.md), and give no Gen 3 steps.

### Symptoms

- Deployment fails during the build phase
- `aws amplifygen3 deploy --logs` shows build errors

### Steps

1. **Read the build log**: the deployment's reason, then its whole log ([debugging.md](debugging-build-runtime.md#build-and-deployment-log)). The `Reason` is capped at 1000 characters: a longer one keeps its first line and the end of the output, with `…` on its own line between them, so the middle of the build output (an install error) is missing. The failed deploy prints the full-log command with the ID filled in ([logs.md](logs.md#read-the-full-build-log-after-a-failed-deploy)); on the next attempt, `aws amplifygen3 deploy --logs` streams it live:

   ```bash
   aws amplifygen3 deployment get --id <id> -e production
   aws amplifygen3 logs get --log-type build -d <id> -e production
   ```

2. **Run the build locally** — Run `npm run build` to catch errors before deploying. Fix any issues.
3. **Check amplify.jsonc** — Verify `deploy.install` and `deploy.build` commands are correct.
4. **Common causes:**
   - Missing dependencies (check `package.json`), or a lock file out of sync with it (`npm error Missing: <pkg> from lock file`): run `npm install` and commit both
   - A file on disk that the upload left out (`Module not found` for a local import while `npm run build` passes): the upload skips `.gitignore` and `.amplifyignore` paths by git's rules: an unanchored pattern matches at any depth, a later `!` line re-includes a path (not one inside an excluded folder), and `.amplifyignore` has the last word. `git check-ignore -v <file>` names the matching `.gitignore` line
   - TypeScript errors (run `npx --no-install tsc --noEmit`)
   - An environment variable the build needs, missing on this environment: the build reads the environment's variables, so compare `aws amplifygen3 var list --all -e production` with `-e preview`
   - A dependency that needs another Node.js version: the build and the app's server code run on Node.js 24 (Linux, arm64), and `.nvmrc` or `package.json` `engines` do not change it. The build has no C/C++ compiler, so a native module needs a version that ships a prebuilt Node.js 24 binary (`No prebuilt binaries found`, then `gyp ERR! ... not found: make`)
   - Incorrect `output_directory` in `amplify.jsonc`
   - A `package-lock.json` whose `resolved` URLs point at a private registry the build can't reach (such as CodeArtifact): the install fails with `E401`. Regenerate the lock file against the public npm registry
   - A pnpm build that fails with `ERR_PNPM_IGNORED_BUILDS`: the build installs the newest pnpm, with no pinned version, and pnpm 11 and later run a dependency's install script only when `allowBuilds` in `pnpm-workspace.yaml` allows it. The failed `deploy` prints the `allowBuilds:` block for the packages pnpm blocked, and `create` names the ones the framework needs. Show the user that list and wait for their yes: each package's install script then runs in the build and on their machine. Add each as `<package>: true` (or run `pnpm approve-builds` locally) in the `pnpm-workspace.yaml` at the workspace root, beside the lock file, never in an app's subfolder; commit it, and redeploy

A deployment that fails with `StatusReasonCode: INTERNAL_SERVICE_ERROR` failed in the service, not in your build. Retry once; if it fails the same way again, the problem is on the service side, so report it in a support case with the deployment ids, once the user says yes ([Reporting Issues](troubleshooting.md#reporting-issues)), and keep working locally meanwhile.

## Blank Page After a Successful Deploy

A deployment that succeeds but serves a blank page usually means `deploy.output_directory` in `amplify.jsonc` does not match what the build writes, so the wrong files were uploaded.

1. **Match the directory to the build** (see [getting-started.md](getting-started.md) "Framework Adapters"): `.amplify` for a build with an Amplify Gen 3 adapter (Next.js, Nuxt, SvelteKit, SSR Astro with `@aws-amplifygen3/adapter-astro`). A static export needs no adapter and uses its framework's own folder: `out` for Next.js `output: 'export'`, `.output/public` for Nuxt with `ssr: false`, `build` for SvelteKit `adapter-static`, `dist` for a static Astro or Vite build.
2. **Run the build locally** and confirm that directory exists and contains the app (for a static build, an `index.html`).
3. **If the directory is right,** read the failed asset and script requests in the access log's web lines ([debugging.md](debugging-access-log.md#access-log-web-lines)): a `404` on `/<prefix>/assets/*.js` is a base path left from another host (Vite `base`, Next.js `assetPrefix` or `basePath`: set it to `/` or remove it), and a script answered `200` with `content_type` `text/html` is a rewrite catching it ([Deep Links Return 404](#deep-links-return-404)).

   ```bash
   aws amplifygen3 logs get --log-type access -e production --filter '{ $.surface = "web" && $.status_code >= 400 }'
   ```

## Images or Files 404 on Some Pages Only

The deploy succeeded and most pages load, but some pages reference an image, script or file that answers 404. Files are served by their exact path, case included, so a reference that matches a file only on a case-insensitive disk (macOS or Windows) works locally and not deployed.

1. **Read the 404 web lines:** each one's `path` is the missing file and its `referer` the page that asked for it ([debugging.md](debugging-access-log.md#access-log-web-lines)). At the default 5% rate, load the page a few dozen times or raise the rate first ([Access Logs Missing](troubleshooting.md#access-logs-missing)).

   ```bash
   aws amplifygen3 logs get --log-type access -e production --filter '{ $.surface = "web" && $.status_code = 404 }'
   ```

2. **Compare the referenced path with the file in the build output**, case included, and redeploy. A 404 is not cached, so the fix shows at once.

## Deep Links Return 404

A single-page app (Vite with React Router, or any client-side router, and no adapter) serves `/`, and clicking through the app works, but opening or reloading any other route (`/settings`) returns a plain-text `Not Found`. A static build gets no fallback route unless `amplify.jsonc` sets one.

1. **Set `"spa_fallback": "/index.html"`** at the top level of `amplify.jsonc` and redeploy: a path with no `.` in its last segment that matches no file then gets `/index.html` with a 200. Not a `"/*"` route, which also answers the scripts and styles with the HTML page. See [core-routes.md](core-routes.md).
2. **A client route with a `.` in its last segment** (`/users/jane.doe`) still gets the 404: rewrite it in `routes` (no `status`, or `200`; a redirect moves the URL to `/index.html`).
