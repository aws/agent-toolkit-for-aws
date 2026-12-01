# Git Connection

`app edit --git <url> --git-branch <branch>` (or `--git .`) connects a github.com or gitlab.com repository and sets branch tracking: production tracks the production branch, preview every other branch. `app edit --git ""` stops every environment's git deploys: confirm first.

An app deploys from one of two sources: **local assets** (whatever `aws amplifygen3 deploy` uploads from your machine or CI) or a **connected git repository**. Only a connected repository deploys automatically; without one, every deploy is an explicit `aws amplifygen3 deploy`.

```bash
# Connect a repository, or change the repository of an already-connected app
aws amplifygen3 app edit --git https://github.com/acme/my-app --git-branch main

# Infer the URL from the local git remotes
aws amplifygen3 app edit --git .

# Retarget the production branch without restating the URL
aws amplifygen3 app edit --git-branch release

# Remove the git integration (destructive beyond the app — see below)
aws amplifygen3 app edit --git ""
```

SSH URLs are accepted and normalized to HTTPS. Only github.com and gitlab.com repositories can be connected; another host (Bitbucket, self-managed GitLab, GitHub Enterprise) fails with `The provided repository URL is not a supported format.`, so deploy such an app with `aws amplifygen3 deploy` instead. `--git-branch` alone requires the app to already be connected.

An app's **production branch** is the one branch its `production` environment tracks: `app get` reads it from there, and shows no `Branch:` row when production tracks a pattern or several branches.

Without `--git-branch`, `app edit --git` keeps the production branch when the repository stays the same; for a different repository, or an app connecting for the first time, it uses the repository's default branch, and `main` when that can't be read. `create --git` without `--git-branch` also uses the repository's default branch. The output says which: `create` prints `Production branch: develop (the repository's default branch)`, and `app edit` prints `- branch: develop (the repository's default branch)`. The production branch can use letters, digits, `-`, `_`, `.` and `/` only; another character fails before anything is written.

**Connecting also sets branch tracking.** `app edit --git` and `app edit --git-branch` point the production environment at the production branch and the preview environment at every other branch (`*`, `!<branch>`), and print both:

```
✓ App updated:
  - git: https://github.com/acme/my-app
  - branch: main
✓ Environment branches updated:
  - production: main
  - preview: every branch except main
```

`app edit --git-branch` on its own changes only the environments, so it prints only the `✓ Environment branches updated:` block.

Each environment keeps the deploy triggers it has. One that tracked no branches gets the triggers `create --git` gives: production deploys on push; preview on push and on pull requests. Preview also deploys fork PRs (each commit after `deployment authorize`), unless the app has a backend, counting one that `--backend add` adds in the same command. When an environment can't be updated, `app edit --git` fails with `The app was updated, but the branches of the <env> environment were not:` and prints the `env edit` command that finishes it, with the triggers it would have set: run it ([troubleshooting-git.md](troubleshooting-git.md)). Other environments are not changed. To track something else, use `aws amplifygen3 env edit --git-branch` afterwards ([Branch tracking](core-env.md#branch-tracking)).

For a GitLab repository, the CLI picks the connected GitLab account, or asks which one to use. `--git-owner <account>` names it instead, and is needed in CI when several GitLab accounts are connected. On `app edit` it goes with `--git`, and it is ignored for GitHub.

The git flags go in the same update as the build settings, so connecting and changing a build command in one invocation is atomic:

```bash
aws amplifygen3 app edit --git . --git-branch main --build-command "npm run build"
```

`aws amplifygen3 app get` reads the connection back: a `Repository:` row and the `Branch:` row above, when one exists. A git build clones only the pushed commit, without its submodules or Git LFS file contents, so in the build a submodule's folder is empty and an LFS-tracked file holds only its pointer text; `aws amplifygen3 deploy` uploads the files as they are on disk.

Several apps can be connected to the same repository and branch, and each one deploys every push to it that its environments track, with no warning. Before connecting a repository, check whether another of the user's apps already deploys it (`aws amplifygen3 app list`, then `app get --app <name>` for its `Repository:` and `Branch:` rows), and ask before adding a second.

**`--git ""` reaches past the app.** It reverts the app to local-asset deploys, and every environment that tracks branches, custom ones included, stops tracking them; their deploy triggers go with them. The output lists each one under `✓ Environment branches cleared:`. Reconnecting with `app edit --git <url>` sets up production and preview again with the triggers above; any other environment needs `env edit --git-branch` again. Confirm with the user before running it. To stop automatic deploys for a single environment without touching the repository, use `aws amplifygen3 env edit` ([core-env.md](core-env.md#branch-tracking)) instead.

If Amplify Gen 3 has no authorization for the repository, the command stops before it creates anything and says what to do: for GitHub, a console page for installing the Amplify Gen 3 GitHub App on the repository's owner; the same from `create --git` and `app edit --git` (`GitHub account '<owner>' is not connected to Amplify.`, or `Amplify can't access the GitHub repository '<owner>/<name>'`); for GitLab, a gitlab.com approval link that expires in 10 minutes (sign in as the account to connect; in CI, a console page). Then run the command again. GitHub has no CLI-only path: that console page needs the AWS console signed in to this account, then GitHub's own sign-in, so give the user the link and wait for them. Installing the app from GitHub's own site, without that console page, does not connect the account: send the user to the link, not to GitHub. The apps' public pages are `https://github.com/apps/aws-amplify-gen-3` (GitHub lists it as "AWS Amplify Gen 3") and, for GitLab, `https://gitlab.com/aws-amplifygen3-app`: they show which app it is, but connecting still goes through the link the CLI prints.

## Two different branch settings

They share a flag name:

| Setting | Scope | Accepts | Purpose |
|---|---|---|---|
| `app edit --git-branch` | Production and preview | A single branch name | The app's production branch: production tracks it, preview every other branch |
| `env edit --git-branch` | One environment | Repeatable branch names or match patterns | Which branches *this environment* deploys from automatically |

The production branch is what the `production` environment tracks (above), so `env edit --git-branch --env production` changes it too, but leaves preview still excluding the old branch. To move the production branch, use `app edit --git-branch`, which sets both. `env edit --git-branch` on any other environment leaves the production branch alone. Connecting a repository is a prerequisite for the per-environment setting. Connecting deploys nothing by itself: each environment keeps serving its current deployment, a CLI upload included, until a push to a branch it tracks or a `deploy`.
