# Promote and Roll Back

`rollback --env <env>` serves the newest succeeded deployment created before the one serving, rebuilds nothing and leaves auto-promote on; `deployment promote --id <id>` picks a specific one. `deploy` has no `--no-promote`: turn auto-promote off with `env edit`, deploy, then promote.

## Deploy Without Promoting

`deploy` has no `--no-promote` flag. Whether a new deployment becomes the active leader is a per-environment setting: turn auto-promote off, deploy, then promote the deployment by id once you have tested it at its unique URL.

```bash
aws amplifygen3 env edit --auto-promote disable --env preview   # once per environment
aws amplifygen3 deploy -e preview                                 # leader unchanged
aws amplifygen3 deployment promote --id <deployment-id> -e preview   # make it the leader
```

`deployment promote` takes the deployment's environment with `--env` (default `preview`): for production, pass `--env production` to all three commands.

Re-enable with `aws amplifygen3 env edit --auto-promote enable --env preview` when you want every deploy to go live again. Promoting does not rebuild.

The deploy output's `Visit:` line still shows the environment URL, which keeps serving the current leader. Test the new deployment at its own URL instead — `Deployment URL` in `aws amplifygen3 deployment get --id <deployment-id> -e <env>`.

For staged traffic shifting instead of a manual promote, see [gradual-deployment.md](gradual-deployment.md).

## Rollbacks

A rollback moves the environment's domain pointer to an earlier deployment. Nothing is rebuilt, so it is the fastest way to get a previous version serving again.

```bash
# Move the domain to the newest succeeded deployment created before the one serving
aws amplifygen3 rollback --env production

# Guard it: only roll back if this deployment is the one currently active
# (a deployment of that environment that isn't live changes nothing and exits 0, RolledBack: false; any other id, another environment's included, exits 249)
aws amplifygen3 rollback --env production --id <broken-deployment-id>

# Roll back to a SPECIFIC earlier deployment of the same environment (an id from deployment list --env production)
aws amplifygen3 deployment list --env production
aws amplifygen3 deployment promote --id <deployment-id> --env production

# Confirm which deployment the environment domain now serves
aws amplifygen3 deployment get --env production
```

`rollback` takes the newest succeeded deployment created before the one serving, by creation time, not the one that served before it. A newer deployment is skipped, so a rollback never moves forward (an aborted canary, or the deployment you rolled back from); a second `rollback` goes one deployment further back. When no succeeded deployment is older, it fails and changes nothing (`no succeeded deployment is older than '<id>', the one it serves now`). The confirmation names the target and its creation time. When it matters which version comes back, pick it from `deployment list` and `deployment promote --id` it. A deployment that aged out ([core-app.md](core-app.md#deployments)) shows `EXPIRED` in `deployment list` and no longer serves: `rollback` skips it and `promote` refuses it (`... is outside the instant rollback window`, exit 251), so deploy its commit again. The earlier deployment comes back as it was deployed, with the variables and secrets it had then; after rotating a leaked secret, fix forward with a new deployment rather than rolling back.

A rollback only moves which deployment serves; it does not turn auto-promote off. With auto-promote on (the default), the next deployment of the environment to succeed goes live over it: one already building, a CLI `deploy`, or the next push to a tracked branch, which redeploys the rolled-back commit if it is still on the branch. To keep the rollback, revert the commit on the branch first, or turn auto-promote off (`aws amplifygen3 env edit --auto-promote disable -e <env>`) before rolling back.

`rollback` and `deployment promote` reuse the built deployment, so they don't need its source. The console's **Redeploy** of a deployment made from an upload deploys that upload again (building it again when it is source code), and the upload is kept for 7 days: after that it fails (`The specified source upload has expired.`), so run `aws amplifygen3 deploy` from the source instead (it always uploads afresh).

`deployment list --env <env>` marks the deployment the environment serves now with `(ACTIVE)` after its ID (`Active` in `--output json`), so a rollback or promote shows as the mark moving. Every deployment keeps its own deployment-scoped URL (`Deployment URL` in `deployment get --id <id> -e <env>`), which always serves that deployment's content and is the reliable place to verify a rollback.

`deployment promote` refuses a deployment of another environment (exit 249): a preview deployment was built with preview's variables and integrations, so to ship the same code to production, deploy it to production.

The environment domain may keep serving the previous content after the pointer moves: responses pass through a shared CDN cache that honors each response's `Cache-Control`. A rollback, promote or abort purges it for the environment's domain right after the switch, and so does a deployment that goes live on its own (auto-promote) or when a gradual rollout reaches 100%, but best-effort: an edge location the purge has not reached, or a purge that failed, keeps serving the old copies (a static site's, served with `s-maxage=31536000`, for up to a year). A browser can also keep a Next.js prerendered page (`public, max-age=3600`) for up to an hour. If `curl -sI <environment-url>` still shows the old `ETag` with a non-zero `Age`, the cached copy is still being served: tell the user, and show the rolled-back version at its deployment URL.

## A broken build at its own URL

When someone reports a bug from a deployment link, find which deployment it is (`deployment list` shows each one's URL), check whether the live one has the bug, and tell them that the link they used keeps serving that old build. Send people the environment's URL, which always serves the live deployment, not a deployment's own URL. Then offer the steps below for the old link.

A rollback moves only the environment's URL. The broken deployment keeps serving at its own URL (`Deployment URL` in `aws amplifygen3 deployment get --id <id> -e <env>`) until it ages out ([core-app.md](core-app.md#deployments)), with the variables it was deployed with and the backend branch the environment uses. To stop people reaching it:

- `aws amplifygen3 deployment disable --id <id> -e <env>` removes the branch and pull-request preview URLs that point at it; its own URL keeps serving. `-e` defaults to `preview`, so pass the deployment's environment.
- `aws amplifygen3 access-control enable --scope non-active -e <env>` puts every non-active deployment URL behind sign-in, and the live one stays public. It needs the app's identity provider first ([access-control.md](access-control.md#scope)).
- If the build exposed a secret, revoke or rotate it where it was issued: a new value reaches only the next deployment ([core-var.md](core-var.md)).
