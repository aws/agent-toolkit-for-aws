# Prebuilt Deploys and CI/CD

`deploy --prebuilt` skips the server-side build and cannot be combined with `--filter`; with a backend, a directory upload adds the `migrations/` folder beside `amplify.jsonc`, and a zip must hold its own. For deploy-on-push prefer native git deploys (`app edit --git`: connecting points production at the production branch and preview at every other branch); GitHub Actions sign in with OIDC and `role-to-assume`.

## Contents

- [Prebuilt Asset Deployment](#prebuilt-asset-deployment)
- [CI/CD Patterns](#cicd-patterns)
  - [Native git deploys (no CI required)](#native-git-deploys-no-ci-required)
  - [GitHub Actions](#github-actions)

## Prebuilt Asset Deployment

Skip the server-side build by deploying prebuilt assets — build once, deploy the same artifact to several environments.

```bash
# Build locally with the app's deploy.build command, then deploy deploy.output_directory
npx @aws-amplifygen3/adapter-nextjs  # Next.js: writes .amplify/ (`npm run build` alone does not)
aws amplifygen3 deploy --prebuilt

# Deploy from a specific zip file
aws amplifygen3 deploy --prebuilt build.zip

# Deploy from a path
aws amplifygen3 deploy --prebuilt dist/build.zip -e production   # after the user confirms
```

When `--prebuilt` is called with no value, the CLI zips the `deploy.output_directory` from `amplify.jsonc` and includes `amplify.jsonc` in the archive so the service can resolve integrations and route behaviors. When called with a value, it accepts a directory (zipped automatically) or a zip file, as a relative or absolute path. Prebuilt directory uploads always include `node_modules`: no server-side build reinstalls dependencies. With no build in the service, browser variables (`NEXT_PUBLIC_`, `VITE_`, `PUBLIC_`) keep the values your local build saw; the environment's variables reach only server code, at runtime. `--prebuilt` cannot be combined with `--filter` (the monorepo app-root flag). With a backend, a `--prebuilt` directory upload also carries `amplify.jsonc` with its `backend.auth`, and the `migrations/` folder beside `amplify.jsonc` unless the directory has a `migrations/` folder of its own. A zip file is uploaded as it is, so it needs `migrations/` at its root: a zip with no migrations at all is applied as a config-only deployment that runs none, and one that leaves out migrations the environment has already applied is refused. If `amplify.jsonc` has no `backend` block but the app still has a backend, a directory upload carries no `migrations/`, and deploy warns `<project>/migrations/ is not uploaded, because amplify.jsonc declares no backend, so this deploy applies none of its migrations`: add the `backend` block back to apply them.

## CI/CD Patterns

There are two ways to deploy on a push. Reach for the native one first.

| | Native git deploys | GitHub Actions (or another CI) |
|---|---|---|
| Setup | One CLI command, no workflow file | A workflow file plus an IAM role for it to assume |
| Credentials | None to manage — Amplify Gen 3 uses its own repository connection | Short-lived, through GitHub's OIDC token and `role-to-assume` |
| Build | Server-side, in Amplify Gen 3's build environment | Wherever you choose (CI runner, or Amplify Gen 3) |
| Use when | A push to a branch should deploy that branch | You need steps Amplify Gen 3 doesn't run: tests as a gate, artifact reuse across environments, matrix builds, manual approval between stages |

### Native git deploys (no CI required)

Connect the repository:

```bash
aws amplifygen3 app edit --git https://github.com/acme/my-app --git-branch main
```

Connecting points production at `main` and preview at every other branch, so a push to `main` deploys to `production` without a workflow file or AWS credentials in CI. An environment keeps a deploy trigger that was turned off: if production doesn't deploy on push, run `aws amplifygen3 env edit --deploy-on-push enable --env production`. See [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking", and [pull-request-deployments.md](pull-request-deployments.md) for PR previews.

The two approaches can coexist: an environment can deploy automatically from a tracked branch while another is driven by a workflow, and explicit `aws amplifygen3 deploy` keeps working either way.

### GitHub Actions

A runner needs an AWS CLI v2 recent enough to have `aws amplifygen3`: a runner image's preinstalled one can be older, so the job below updates it. `@aws-amplifygen3/*` packages install from the public npm registry, so `npm ci` needs no registry setup.

Use this when you need a gate the native path doesn't provide — running tests before deploying, for instance. For a plain deploy-on-push, prefer the native path above. It signs in with GitHub's OIDC token and an IAM role the workflow assumes (`role-to-assume`), so no long-lived AWS keys sit in CI secrets:

```yaml
name: Deploy to Amplify Gen 3
on:
  push:
    branches: [main]

permissions:
  id-token: write   # lets the job request GitHub's OIDC token
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: "22"
      - run: npm ci
      - run: npm test                                  # the gate
      - run: |                                          # the latest AWS CLI v2, outside the checkout that deploy uploads
          cd "$RUNNER_TEMP"
          curl -sSfo awscliv2.zip https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip   # -aarch64 on an Arm runner
          unzip -q awscliv2.zip && sudo ./aws/install --update
          aws --version && aws amplifygen3 help > /dev/null
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/github-deploy
          aws-region: us-east-2                       # the Region the app lives in
      - run: aws amplifygen3 deploy -e production
```

The role's trust policy must limit it to this repository and branch: any GitHub repository's workflow can get a token with this audience, so without the `sub` condition any of them could assume the role. It needs GitHub's OIDC provider (`token.actions.githubusercontent.com`, audience `sts.amazonaws.com`) registered in IAM:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": { "StringEquals": {
      "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub": "repo:acme/my-app:ref:refs/heads/main"
    } }
  }]
}
```

A job with a GitHub `environment:` sends `repo:<owner>/<repo>:environment:<name>` as `sub` instead; a role that several such jobs use lists each value. Creating the provider and the role waits for the user's yes, like any IAM resource.

The job deploys the app its checkout's `amplify.jsonc` names, so commit the file: without it, `deploy` in CI exits `252` (`APP_NAME_NOT_CONFIRMED`) unless `--app` or `--yes` is passed, so pass `--app <name>`.

To build once and deploy the same artifact to several environments: run the app's `deploy.build` command (`npx @aws-amplifygen3/adapter-nextjs` for Next.js) in one job and upload `deploy.output_directory` with `actions/upload-artifact` (with `include-hidden-files: true` for `.amplify`: the action skips files in folders whose name starts with `.`); each later job checks out the repository (for `amplify.jsonc`), downloads the artifact and runs `aws amplifygen3 deploy --prebuilt -e staging`, then `-e production` in a job with a GitHub `environment:` approval gate. For an app with a backend, the checkout also supplies the `migrations/` folder beside `amplify.jsonc`, which `deploy --prebuilt` adds to the directory upload.
