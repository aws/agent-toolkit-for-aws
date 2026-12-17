# Pull Request Deployments

Amplify Gen 3 supports automatic pull request (PR) deployments for apps stored in GitHub or GitLab. When a pull request's source branch (the branch it merges from, not the one it targets) is a branch an environment tracks, and that environment has `--deploy-on-pull-request` enabled, Amplify Gen 3 triggers a deployment to that environment (typically `preview`), posts status updates directly on the PR, and provides a live preview URL once the deployment completes.

## Contents

- [Prerequisites](#prerequisites)
- [How It Works](#how-it-works)
- [Configuring PR Deployments](#configuring-pr-deployments)
- [Fork Repository Authorization](#fork-repository-authorization)
- [GitHub Checks Integration](#github-checks-integration)
- [Common Scenarios](#common-scenarios)

## Prerequisites

1. **The app is connected to a git repository** (`aws amplifygen3 app edit --git <repo-url>`).
2. **The environment tracks the PR's source branch** (`aws amplifygen3 env edit --git-branch <pattern>`) — the environment's patterns, not the app's production branch. The branch the PR targets plays no part: a PR from `feat/login` into `main` builds on an environment that tracks `feat/*` or `*`, and not on one that tracks only `main`.

See [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking" for both. Connecting the repository makes `preview` track every branch except the production branch, so a same-repository PR from any other branch builds on `preview`, whatever it targets. `--deploy-on-pull-request` is per environment, so `preview` can build PRs while other environments ignore them. Fork PRs need more; see [Fork Repository Authorization](#fork-repository-authorization).

## How It Works

1. **PR opened from a tracked branch** — Amplify Gen 3 detects the new pull request and triggers a deployment to each environment that tracks the PR's source branch and has `--deploy-on-pull-request` enabled. A PR whose source branch the environment does not track is ignored, whatever branch it targets.
2. **Status comment posted** — Amplify Gen 3 adds a comment on the PR with deployment details and a link to the Amplify Gen 3 console.
3. **Status updates** — The comment shows the deployment in progress, and is updated in place when it ends: ready, failed or cancelled.
4. **Preview URL added** — When the deployment succeeds, the PR's preview URL is added to its comment and check. A PR has one preview URL in each environment, which serves the PR's newest deployment there; each deployment also keeps its own URL (`deployment list`), so you can share an exact version. With auto-promote on (the default) the PR's deployment also becomes the environment's leader, so the environment URL serves the PR's code until the next deployment; the same goes for a push to any other tracked branch ([Keep the environment URL on one branch](#keep-the-environment-url-on-one-branch) shows how to hold it on one). The deployment also shows as a GitHub Check.
5. **New commits retrigger** — If additional commits are pushed to the PR branch, the process repeats automatically and the PR's status comment is updated for the new deployment. Each build is the PR's head commit as pushed, not merged with its base branch. On GitHub, opening, reopening or pushing to the PR builds; other changes, such as a new base branch or title, don't. On a fork PR, each new commit first needs `aws amplifygen3 deployment authorize <commit-hash>` again (see [Fork Repository Authorization](#fork-repository-authorization)).
6. **Closing or merging the PR takes its preview URL down** — in every environment, the PR's preview URL stops serving; reopening the PR deploys it there again. The PR's deployments stay in `deployment list`, each at its own URL until it ages out ([core-app.md](core-app.md#deployments)).
7. **With a backend, a pull request uses its source git branch's backend branch** — outside `production`, a same-repository PR's deployments run on the branch of the git branch the PR comes from, the one that branch's pushes use, so the PR and its branch share one database and one backend URL. A PR gets no branch of its own, and merging or closing it deletes nothing: the git branch's branch stays until `branch delete`. If the git branch has no backend branch yet, the first deployment of the branch or of its PR creates it empty and applies `migrations/`; no data is copied from another branch ([backend-environments.md](backend-environments.md)). For a database of its own, give the work its own environment (`env create`).

## Configuring PR Deployments

```bash
# Connect the repository (once per app); preview then tracks every branch except main
aws amplifygen3 app edit --git https://github.com/acme/my-app --git-branch main

# Track the branches PRs come from, on the environment that should build them
# (connecting already gives preview every branch except main; this replaces that set)
aws amplifygen3 env edit --git-branch "feat/*" --git-branch "fix/*" --env preview

# Turn same-repo PR builds on for that environment
aws amplifygen3 env edit --deploy-on-pull-request enable --env preview

# Additionally allow PRs opened from forks (each commit still needs authorizing)
aws amplifygen3 env edit --deploy-on-fork-pull-request enable --env preview
```

`--git-branch` **replaces** the tracked set, and enabling a trigger on an environment that tracks no branch fails with exit 248 (turning one off there exits 0: it is already off); see [core-env.md](core-env.md) "Branch tracking".

The three triggers are independent **to write**: `--deploy-on-push`, `--deploy-on-pull-request`, and `--deploy-on-fork-pull-request` are separate settings, and editing one carries the other two forward untouched, so enabling fork PRs never flips the same-repo trigger as a side effect. On an app with a backend, an edit sends the fork trigger off instead, since it can't be on there.

They are **not** independent when a pull request arrives. The fork check is nested inside the PR check: Amplify Gen 3 first requires `--deploy-on-pull-request` to be enabled, and only then, for a fork PR, additionally requires `--deploy-on-fork-pull-request`. So a fork PR needs **both** enabled. Enabling only the fork trigger builds nothing.

## Fork Repository Authorization

Anyone who can fork a repository can open a pull request against it, so building fork PRs automatically would run untrusted code. Amplify Gen 3 does not: three things must all be true before a fork PR's code is built.

An app with a backend never builds a fork PR, whatever its triggers: the fork would run against the backend's databases. `create`, `env create` and `app edit --git` turn no fork trigger on for it, and `env edit --deploy-on-fork-pull-request enable` is refused before anything is written (`App '<app>' has a backend, so environment '<env>' can't deploy pull requests from forked repositories`, exit 248). On some apps with a backend, `env get` still shows preview's fork trigger as enabled: the service ignores it, and an `env edit` of that environment's triggers turns it off. A fork PR that arrives is dropped with no comment or check on the PR. Its same-repository PRs deploy as usual. Fork contributors to such an app get a review, not a preview; a maintainer can deploy their branch with `aws amplifygen3 deploy` after pulling it, once the user has read its diff (install scripts, the lock file, `amplify.jsonc`) and said yes: it runs the fork's code with the environment's role and against its database.

1. **The environment builds pull requests at all** — `aws amplifygen3 env edit --deploy-on-pull-request enable`. This gate is checked first and applies to every PR, fork or not. A fork PR on an environment without it is dropped before the fork trigger is even consulted.
2. **The environment allows PRs from forks** — `aws amplifygen3 env edit --deploy-on-fork-pull-request enable`. An *additional* gate on top of step 1, not a replacement for it. Fork PRs skip branch-pattern matching entirely (the branch lives in the fork's namespace), but the environment must still track at least one branch for the triggers to take effect.
3. **A maintainer authorizes the exact commit** — `aws amplifygen3 deployment authorize <commit-hash>`. Enabling both triggers only allows the event to be parked; it does not start a build. The build runs the fork's code, its install scripts included, with the environment's role (the role the CLI creates has `PowerUserAccess`) and the environment's variables and secrets: run `authorize` only after the user has read that commit's diff (scripts, the lock file, `amplify.jsonc`) and said yes, and say what the build can reach when you ask. For fork PRs, prefer an environment of their own with a narrow `--role-arn` and no secrets.

Both triggers in one command:

```bash
aws amplifygen3 env edit \
  --deploy-on-pull-request enable \
  --deploy-on-fork-pull-request enable \
  --env preview
```

When a PR from a fork is opened on an environment with both triggers enabled, Amplify Gen 3 parks the webhook event and posts a comment with a link to authorize the deployment. Authorizing replays that parked event, which is what creates the deployment. A commit authorized before its event arrives builds when the event arrives.

**No deployment exists until authorization happens.** A fork PR awaiting approval does not appear in `aws amplifygen3 deployment list` at all — it is not a deployment in a waiting state, it is an unbuilt webhook event. Once authorized, the deployment shows up and behaves like any other.

### Authorize via CLI

```bash
# Authorize the commit for a preview deployment (preview is the default)
aws amplifygen3 deployment authorize <commit-hash>

# Authorize against a different environment
aws amplifygen3 deployment authorize <commit-hash> -e staging
```

The commit hash is positional and required, and it must be the **full 40-character hex SHA** of the pull request's head commit. An abbreviated hash is rejected before any API call, because the service matches the parked event on the exact SHA. Uppercase is accepted and folded to lowercase.

Get it from the pull request, not from your local checkout — a maintainer approving someone else's fork PR does not have that commit checked out:

```bash
gh pr view <pr-number> --json headRefOid --jq .headRefOid
```

Use the head commit, not a merge commit. The authorization link in Amplify Gen 3's PR comment carries the same SHA.

`aws amplifygen3 deployment list` cannot give you the commit: its table has five columns — `DEPLOYMENT ID`, `ENVIRONMENT`, `STATUS`, `CREATED AT`, `URL` (the deployment's own address). (`aws amplifygen3 deployment get --id <deployment-id>` does print a `Commit` line for a git-sourced deployment, which is useful *after* the build exists.)

Authorization is scoped to the exact commit. Approving one commit does not approve later commits pushed to the same PR, so a contributor cannot swap in different code after a maintainer has approved a specific SHA.

`authorize` records the authorization whether or not an event is waiting, and exits 0. Every call, the first or a repeat, replays the commit's parked event if there is one. `Outcome` (`--output json`) is `ACCEPTED` the first time a commit is authorized and `ALREADY_ACCEPTED` after that; neither says whether a build started. A call that fails can still have recorded the authorization, so authorize only a commit you have reviewed, and retry a failed call: the retry replays a waiting event. Check `aws amplifygen3 deployment list -e <env>` for the deployment.

When `authorize` succeeds and no deployment appears, no event for that commit was waiting on that environment: one of the two PR triggers is off, the app has a backend, or the app is not connected to a repository (so nothing was parked), the hash is not the PR's head commit, or `-e` names another environment than the one the event is parked on (default `preview`). The authorization stays recorded for 90 days: a fork-PR event for that commit that arrives on that environment in that time builds without another `authorize`.

`deployment authorize` fails when:

- **The environment or app does not exist**: `Environment with name '<env>' not found in app '<app>'` or `App with name '<app>' not found` (exit 249).
- **The commit hash is malformed** — not 40 hex characters. Rejected locally, without a round trip (exit 252).

### Authorize via Console

Follow the authorization link posted by Amplify Gen 3 on the pull request comment. The console page shows the pull request and commit named in the link itself: before approving there, check that its commit is the head of the pull request you reviewed (`gh pr view <pr-number> --json headRefOid`), or authorize from the CLI with that hash.

## GitHub Checks Integration

Amplify Gen 3 reports deployment status as GitHub Checks on the pull request. This gives visibility into:

- Whether the build succeeded or failed
- The current deployment status
- A link to the preview once it succeeds, otherwise to the deployment in the Amplify Gen 3 console

Teams can require a successful Amplify Gen 3 deployment before merging: in a branch protection rule or ruleset, require the `Amplify Gen 3: <app> (<env>)` check and set its source to the GitHub App GitHub lists as "AWS Amplify Gen 3", so a status or workflow job with the same name can't satisfy it. On a private repository GitHub offers these rules only on paid plans.

## Common Scenarios

### Standard workflow (same-repo PR)

Review the code and the live preview; new commits retrigger it. Merging deploys production only when production tracks the PR's target branch with push deploys on, as connecting the repository sets up for the production branch; otherwise run `aws amplifygen3 deploy -e production` once the user says yes.

### Push and PR triggers on one environment

A push deploys when the pushed branch is tracked, and a PR deploys when its source branch is tracked: both check the same branch. So an environment with both triggers on starts two deployments of each new commit on an open PR from a tracked branch, a push deployment and a PR deployment. Both come from that one branch, so they run one at a time: the second builds the commit again after the first, or, when neither has started yet, only the newer runs and the older ends `CANCELLED` with reason `COLLAPSED` (when that is the PR deployment, the PR's comment and check show it cancelled). `create --git` turns both on for `preview`, which tracks every branch except the production branch, so PR commits get two deployments there until one trigger is off (`app edit --git` does the same for a `preview` that tracked nothing, on an app with no backend).

To build each PR commit once, keep one trigger on that environment:

```bash
# Only branches with an open PR deploy, as PR deployments
aws amplifygen3 env edit --deploy-on-pull-request enable --deploy-on-push disable --env preview

# Or: every push to a tracked branch deploys, PR or not, and PRs add no second build
aws amplifygen3 env edit --deploy-on-push enable --deploy-on-pull-request disable --env preview
```

With only the PR trigger on, a feature branch with no open PR is not deployed on this environment. `aws amplifygen3 env get --env <env> --output json` shows the tracked set under `SourceConfig.GitSource.BranchMatchPatterns` and the triggers under `DeploymentTriggerEvents`. `aws amplifygen3 deployment get --id <deployment-id> -e <env>` shows a deployment's commit, which tells you whether two deployments built the same one.

### Keep the environment URL on one branch

With auto-promote on (the default), each successful deployment becomes the environment's leader, so the environment URL serves whichever tracked branch or PR deployed last. To hold it on one branch, give PR previews their own environment:

```bash
# preview follows main: pushes to main deploy, PRs do not
aws amplifygen3 env edit --git-branch main --deploy-on-push enable --deploy-on-pull-request disable --env preview

# PR previews deploy to their own environment, with their own URL: track the branches PRs come from
aws amplifygen3 env create --name pr-preview --git-branch "*" --git-branch "!main"
aws amplifygen3 env edit --deploy-on-pull-request enable --deploy-on-push disable --env pr-preview
```

`env create --git-branch` turns on push deploys only, so the PR trigger is turned on, and push turned off, with `env edit` afterwards. A new environment has its own variables, integrations and role ([core-env.md](core-env.md) "Environments"), so set up what the app needs there before relying on it. Every PR and branch deployment keeps its own URL either way. If the environment URL should only ever change by hand, turn auto-promote off instead (`aws amplifygen3 env edit --auto-promote disable --env preview`) and promote by id; then no push goes live by itself.

### Fork-based contributions

For open-source or cross-team workflows where contributors fork the repository, on an app with no backend:

1. Maintainer enables both PR triggers once: `aws amplifygen3 env edit --deploy-on-pull-request enable --deploy-on-fork-pull-request enable --env preview`
2. Contributor opens a PR from their fork; Amplify Gen 3 parks the event and posts a comment asking for authorization
3. Maintainer authorizes the head commit — `aws amplifygen3 deployment authorize <commit-hash>`, or the console link in the comment
4. The parked event replays, the deployment is created, and the preview builds
5. Every new commit the contributor pushes needs authorizing again

### Disabling PR deployments

Four levels, narrowest first. Pick the narrowest one that achieves what the user asked for.

```bash
# 0. Stop building fork PRs only, keep same-repo PR previews working
aws amplifygen3 env edit --deploy-on-fork-pull-request disable --env preview

# 1. Stop building ALL PRs for one environment (fork PRs included, since this is
#    the outer gate), keeping the repo and branch tracking intact
aws amplifygen3 env edit --deploy-on-pull-request disable --env preview

# 2. Stop the environment tracking any branch — disables PR builds AND push deploys for it
aws amplifygen3 env edit --git-branch "" --env preview

# 3. Remove the git integration from the app entirely
aws amplifygen3 app edit --git ""
```

Option 3 is destructive beyond the app: it reverts deploys to local assets and clears every environment's tracked branches and triggers, so no environment deploys on a push or pull request any more. Reconnecting the repository sets up production and preview again as [core-git.md](core-git.md) describes; any other environment needs `env edit --git-branch` again. Confirm with the user before running it. Its output lists each environment it cleared:

```
✓ App updated:
  - git: (removed — reverted to local-asset deploys)
    Git integration removed. Deploys now use local assets, and pushes to the repository no longer deploy.
✓ Environment branches cleared:
  - production: no longer tracks any branch
  - preview: no longer tracks any branch
```

`env edit --git-branch ""` cannot be combined with any of the `--deploy-on-*` triggers (clearing the branches leaves them nothing to act on), and `app edit --git ""` cannot be combined with `--git-branch` or `--git-owner`. Both combinations fail without changing anything.
