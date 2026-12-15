# Deployments Stuck, Cancelled, Missing or on the Wrong Branch

A deployment that stays in progress (no command cancels a queued or running one) or was cancelled (`COLLAPSED`), pushes or pull requests that start no deployment, one commit built twice, an environment URL that serves another branch, or production using preview's resources: the checks, in order, and the fix for each.

## Deployment State Issues

### Deployment stuck or taking too long

- Builds that run past the account's build time limit fail: 60 minutes on most accounts; some accounts, new ones among them, get 15 or 30 minutes.
- Check status:

  ```bash
  aws amplifygen3 deployment get --id <deployment-id> -e <env>
  ```

- No command cancels a deployment that is queued or running: `deployment abort` stops only a gradual rollout ([gradual-deployment.md](gradual-deployment.md)). A new `deploy` from the same source waits behind the running one ([deployment-deploy.md](deployment-deploy.md)), so deploying again does not unstick it.
- If it stays `IN_PROGRESS` and `aws amplifygen3 logs get --log-type build -d <deployment-id>` (which includes an app's `[migrate]` lines) prints nothing new, check whether it changes a database setting: such a deployment waits in its Migration step until the database has applied it, which can take several minutes ([backend-deploy.md](backend-deploy.md)). Otherwise, after several minutes with no new lines, report it in a support case with the Deployment ID and region, once the user says yes ([Reporting Issues](troubleshooting.md#reporting-issues)).

### Deployment FAILED

See [Build Failures](troubleshooting-build.md#build-failures).

### Deployment cancelled

`Deployment cancelled.` with `StatusReasonCode` `COLLAPSED` (`deployment get --id <id> -e <env> --output json`) means a newer deployment queued for the same environment (from the same Git branch, for a Git deploy) replaced it before it started: only the newest waiting deployment runs ([deployment-deploy.md](deployment-deploy.md)). Check `deployment list` for the live one before deploying again.

## Preview Not Deploying

If pushes or PRs produce no deployment, work down this list. Each step is a distinct precondition, and all of them must hold. Background: [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking".

1. **Is the app connected to a repository?** `aws amplifygen3 app get` prints `Repository:` and `Branch:` rows when it is. If not: `aws amplifygen3 app edit --git <repo-url> --git-branch main`, which also points production at `main` and preview at every other branch.
2. **Does the environment track the branch being pushed to, or the PR's source branch?** A PR is matched by the branch it comes from, not the one it targets. Tracked branches are per environment: check `SourceConfig.GitSource.BranchMatchPatterns` (and the triggers, `DeploymentTriggerEvents`) in `aws amplifygen3 env get --env preview --output json` (the text output shows neither), and set them with `aws amplifygen3 env edit --git-branch main --env preview` (the list replaces the tracked set).
3. **Are the deploy triggers enabled?** `aws amplifygen3 env edit --deploy-on-push enable --deploy-on-pull-request enable --env preview`. Exit 248 (`does not track any branch`) means step 2 is missing.
4. **Is the PR from a fork?** It needs `--deploy-on-pull-request` and `--deploy-on-fork-pull-request` both enabled, then `aws amplifygen3 deployment authorize <full-40-char-sha>` per commit; until then it is not in `deployment list`. An app with a backend never deploys a fork PR, and posts nothing on it. `deployment authorize` succeeds whether or not an event is waiting; if no deployment follows, none was: a trigger is off, the app has a backend, the hash is not the PR's head commit, or `-e` names another environment. See [pull-request-deployments.md](pull-request-deployments.md) "Fork Repository Authorization".
5. **Does the head commit's message contain `[skip ci]`, `[ci skip]`, `[no ci]`, `[skip amplify]` or `[amplify skip]`?** In any case and anywhere in the message, body included, it makes the push or pull-request commit build nothing, even when earlier commits in the same push had none: a push leaves no deployment, check or message, and a GitHub pull request from the same repository gets only a `Deployment skipped` check. Push a commit without it.
6. **Did a deployment start and then fail?** `aws amplifygen3 logs get`, or `aws amplifygen3 logs get --log-type build -d <deployment-id>` for build output.

## Same Commit Built Twice

Two deployments of one pull-request commit on the same environment mean both its triggers fired: the environment tracks the PR's source branch, so the push deploys, and a PR is matched by that same branch, so the PR deploys too. Keep only one of the two triggers on that environment ([pull-request-deployments.md](pull-request-deployments.md#push-and-pr-triggers-on-one-environment)); `aws amplifygen3 deployment get --id <deployment-id>` shows each deployment's commit.

## Environment URL Serves Another Branch

With auto-promote on (the default), each successful deployment becomes the environment's leader, so the environment URL serves whichever tracked branch or PR deployed last; after connecting a repository, preview tracks every branch except the production branch. To hold the URL on one branch, give PR previews their own environment, or turn auto-promote off and promote by id ([pull-request-deployments.md](pull-request-deployments.md#keep-the-environment-url-on-one-branch)).

## Production Using Wrong Resources

If production uses preview resources:

1. Check environment-specific variables: `aws amplifygen3 var list --all --env production`
2. Verify integrations are connected to production: `aws amplifygen3 integration get --name <name>` (`integration list` shows only the apps each one is connected to)
3. Confirm deployment was made with `-e production` flag
