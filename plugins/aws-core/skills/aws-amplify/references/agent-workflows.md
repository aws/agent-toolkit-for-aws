# Agent Workflows

Decision trees for the common multi-step requests, the ordering rules that prevent failures across topics, and the checks before you tell the user the app is ready. Topic detail lives in the linked files; error messages and fixes are in [troubleshooting.md](troubleshooting.md).

## Contents

- [Command Output Parsing](#command-output-parsing)
- [Decision Trees](#decision-trees)
  - [User wants to deploy](#user-wants-to-deploy)
  - [User wants automatic deploys from git (on push, or on PR)](#user-wants-automatic-deploys-from-git-on-push-or-on-pr)
  - [User wants to stop automatic deploys](#user-wants-to-stop-automatic-deploys)
  - [User wants to add a database, file storage, or AI](#user-wants-to-add-a-database-file-storage-or-ai)
  - [User wants a firewall, their own WAF rules, or to see blocked requests](#user-wants-a-firewall-their-own-waf-rules-or-to-see-blocked-requests)
  - [User wants to put their own domain on the app](#user-wants-to-put-their-own-domain-on-the-app)
  - [User wants only signed-in people to open the site (access control)](#user-wants-only-signed-in-people-to-open-the-site-access-control)
  - [User wants to configure or change the identity provider](#user-wants-to-configure-or-change-the-identity-provider)
  - [User wants sign-up and sign-in for the app's own users (backend auth)](#user-wants-sign-up-and-sign-in-for-the-apps-own-users-backend-auth)
- [Sequencing Rules](#sequencing-rules)
- [Before You Hand Off](#before-you-hand-off)
- [More Agent Guidance](#more-agent-guidance)

## Command Output Parsing

Run every command without a prompt. Agent sessions run in CI mode (the CLI sets `CI=true` for a recognized agent unless `CI` is already set), where a command that would prompt exits `252` and names the flag or stdin form that answers it: pass the flags an `edit` would ask for, pipe a secret on stdin ([core-var.md](core-var.md)), and add `--yes` to a delete, `revoke`, `local reset` or a `deploy` whose app name needs confirming only after the user's go-ahead (SKILL.md Critical Rule 3, Backend Rule 6; the deploy case: [command-output.md](command-output.md#aws-amplifygen3-deploy)). When you will read the result, add `--output json` and parse that (with `jq` or `--query`) instead of the text view ([command-output.md](command-output.md)). Shapes: [cli-json-output.md](cli-json-output.md).

## Decision Trees

### User wants to deploy

```
1. Does amplify.jsonc exist in app root?
   YES -> use it; do NOT overwrite it. Proceed to step 2
   NO  -> Does package.json exist?
          YES -> run `aws amplifygen3 create` (detects the framework, writes amplify.jsonc)
          NO  -> Is there an index.html (in the app root or in public/)?
                 YES -> a plain HTML site, which has nothing to build: run
                        `aws amplifygen3 create` (it writes amplify.jsonc), then
                        follow getting-started.md, "A plain HTML site", instead
                        of step 2
                 NO  -> ask user what they want to deploy

2. Run `aws amplifygen3 deploy`
   - Default targets preview
   - If `app get` shows a repository and this environment deploys on push, say a push to its branch deploys too, and offer to commit and push (with the user's go-ahead); `deploy` uploads the working tree, uncommitted edits included
   - If user said "production" -> confirm, then `aws amplifygen3 deploy -e production`
```

Without `create`, detect the framework from `package.json` dependencies (`next`, `nuxt`, `astro`, `@sveltejs/kit`). Adapters and output directories: [getting-started.md](getting-started.md) "Framework Adapters".

### User wants automatic deploys from git (on push, or on PR)

```
1. Is the app connected to a repository?
   Run `aws amplifygen3 app get` — look for `Repository:` / `Branch:` rows.
   NO  -> Say that each push to <branch> will then deploy `production`
          with no prompt, and wait for the user's yes. Then
          `aws amplifygen3 app edit --git <repo-url> --git-branch <branch>`
          This also points production at <branch> and preview at every
          other branch (a preview that tracked nothing also gets push and
          PR deploys). If it fails with a not-connected/can't-access
          error, give the user the link the CLI printed. You cannot
          resolve auth.

2. Only if the user wants something other than that, change the
   environment's branches and trigger together:
   `aws amplifygen3 env edit --git-branch <pattern> --deploy-on-push enable --env <env>`
   For PR previews use --deploy-on-pull-request instead, on an environment that tracks the branches PRs come from (their source branch, not the one they target). Both triggers on one environment start two deployments of each PR commit ([pull-request-deployments.md](pull-request-deployments.md) "Push and PR triggers on one environment").
```

Details: [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking"; PRs and forks: [pull-request-deployments.md](pull-request-deployments.md).

### User wants to stop automatic deploys

Pick the narrowest action that matches the request: [pull-request-deployments.md](pull-request-deployments.md) "Disabling PR deployments". To stop push deploys only, `aws amplifygen3 env edit --deploy-on-push disable --env <env>`. `app edit --git ""` is the widest (it stops every environment's git deploys and clears their tracked branches) and needs confirmation.

### User wants to add a database, file storage, or AI

1. Ask the user for the existing resource (DSQL cluster ARN; S3 bucket name or ARN). Amplify Gen 3 does not create it. Never invent an ARN, bucket name, or model ID: `connect` refuses a bucket or cluster that does not exist, and a real one that is the wrong resource connects the app to it. If the user has none, it is created outside Amplify Gen 3 first: with the user's go-ahead, create it with the AWS CLI (the DSQL "Quick start" has the commands), or let the user create it. For Bedrock, check the account can call the model ([integration-aws.md](integration-aws.md) "Prerequisite: model access").
2. Follow the service's "Quick start" in [integration-aws.md](integration-aws.md): connect, install the SDK, write the code.
3. Deploy, then verify with `aws amplifygen3 integration get --name <name>`.

### User wants a firewall, their own WAF rules, or to see blocked requests

Every app already has the managed Secured by default firewall; act only on what was asked. The trap: a custom Web ACL needs a paid plan, must be `CLOUDFRONT` scope in `us-east-1` whatever the app's region, and is created by the user, never by Amplify Gen 3. The rest: [firewall.md](firewall.md).

### User wants to put their own domain on the app

`-e` defaults to `preview`, so a production domain needs `-e production`; the domain then follows that environment's leader. The trap: `domain verify --watch` alone stops after 60 s and exits `10` while still verifying, so pass `--timeout 10m`. The rest: [domains.md](domains.md).

### User wants only signed-in people to open the site (access control)

Configure the app's identity provider first (`access-control edit --type <team|oidc>`, with no `--env`; `enable` fails without one), then gate each environment. The trap: an environment that already has access control on takes `edit --env`, not `enable`, and exit `10` means still provisioning, not failed. The rest: [access-control.md](access-control.md). It gates the website only: the backend still answers requests that carry the publishable key, and grants and RLS keep its data private; for the app's own user accounts, use the backend's sign-in (next tree).

### User wants to configure or change the identity provider

One provider per app, set with `access-control edit --type <team|oidc>` and no `--env` (a bare `access-control edit` exits `252`). The trap: in an agent session pipe the OIDC client secret on stdin (the hidden prompt is refused), register `https://auth.amplify.app/callback` with the provider, and a team provider never replaces an existing one, OIDC or team, in place. The rest: [identity-provider.md](identity-provider.md).

### User wants sign-up and sign-in for the app's own users (backend auth)

The backend's sign-in gives the app its own user accounts, and RLS uses them to decide which rows each user sees. It is separate from access control: the gate's identity never reaches the backend. Full detail: [backend-auth-config.md](backend-auth-config.md), [backend-auth-grants-rls.md](backend-auth-grants-rls.md), [access-control.md](access-control.md#access-control-or-backend-sign-in).

```
1. Which sign-in?
   - Only people the identity provider already holds (a team, a partner tenant) should open the site
     -> access control (tree above), not backend sign-in.
   - The app's users sign up, sign in and own their data -> backend sign-in. It needs a backend
     (`local init --type fullstack`). Email and password sign-in is on by default.
   - Both at once: separate sign-ins. The gate never supplies the backend's user JWT, so RLS cannot see
     who passed the gate.

2. Backend sign-in -> backend-auth-config.md (settings), backend-auth-signin.md (sign-in calls), backend-auth-grants-rls.md
   (grants and RLS) and backend-sdk-auth.md.
   A deployed backend's settings go in amplify.jsonc backend.auth; `deploy` sends them with migrations/ and the
   environment's backend applies them. The local stack reads the same root backend.auth at boot (re-run `local run`
   after editing it or .secrets/client_secrets.env). Browser code can sign in against a deployed backend once `backend.auth` trusts the site's
   origin, which it does for its environment's own Amplify URLs and custom domains without an entry (`deploy` sends them); list in
   trustedOrigins only an origin Amplify does not host, and a backend.auth replaces
   the defaults whole, so it keeps "emailAndPassword": {"enabled": true}; server code that calls /auth itself must send a trusted Origin (the SDK does).
```

## Sequencing Rules

These ordering constraints prevent common failures across topics; each topic file has its own:

- MUST have `amplify.jsonc` before the first `aws amplifygen3 deploy`: `aws amplifygen3 create` writes it, and so does `aws amplifygen3 local init`, so a project `local init` set up needs no `create`. Without the file, an agent's `deploy` exits `252` (`APP_NAME_NOT_CONFIRMED`) unless `--app` or `--yes` is passed. With `--app` it creates a missing app and its IAM roles without asking, so a typo in `--app` creates a new app, and the deploy that creates it writes no `amplify.jsonc`
- SHOULD run `npm run build` locally before deploying, as an early check for build errors (recommended, not required: the build service runs `deploy.install` and `deploy.build`)
- MUST deploy after connecting an integration or setting a variable; neither takes effect at runtime until the next deployment
- MUST confirm with the user before `aws amplifygen3 deploy -e production`, `aws amplifygen3 app edit --git ""`, any `delete`, `domain remove`, and `aws amplifygen3 access-control disable` (it does not prompt, and every deployment in the environment becomes public); the full list is SKILL.md Critical Rule 3
- MUST pass `--timeout` (for example `10m`) with every `--watch` in an agent or CI session (`domain verify`, `access-control enable` / `edit`, `network create` / `edit`); `--watch` alone stops after 60 s and exits 10 while the change is still in progress
- SHOULD tell a user who asks to add sign-in that email and password sign-in is already on: with no `backend.auth` the backend uses the default settings, which enable it ([backend-auth-config.md](backend-auth-config.md)). Do not write a `backend.auth` only to turn it on
- SHOULD ask the user, whenever you do write `backend.auth`, for a friendly app name to set as `appName` (highly recommended): it is the name the app's users see on the sign-in pages, in auth email, in authenticator apps and on passkeys. If they want none, leave it out: the users then see "App", and `deploy`, `local run` and `env edit --auth-config` warn that it is not set ([backend-auth-signup-email.md](backend-auth-signup-email.md))
- MUST re-run `aws amplifygen3 local run` after editing `amplify.jsonc` `backend.auth` or `.secrets/client_secrets.env`; the local auth server reads them only at boot

## Before You Hand Off

Before you tell the user the app is ready, check what they will see on the deployed URL:

- Text that states a fact matches the data behind it: advertised hours, prices, dates and counts agree with the slots, rows or settings the app actually uses.
- Every link and button on the deployed URL leads somewhere that works; open each one, not just the home page. An API or `curl` check does not show the page: load each page you changed in a headless browser yourself, use its controls and look at the result, signed in and signed out. With none installed, ask the user once to agree to the download, then `npx -y playwright install chromium`. If you could not run one, say you did not see the page.
- Tell the user about any mismatch you could not fix, rather than leaving it for them or their customers to find.
- Right after an environment's first deploy, an intermittent error for up to a minute is the new URL reaching every edge location, not a broken deploy: check again a minute later.

## More Agent Guidance

- What each command prints, the check after each step, and CLI `help`: [command-output.md](command-output.md).
- Talking to a user who is not a developer (plain terms, what to leave out): [non-technical-users.md](non-technical-users.md).
- Reaching a private resource in an existing VPC (`network create`, the operator role): [networking-vpc.md](networking-vpc.md).
- What not to suggest or do (IAM and infrastructure, cost, `.env` files, the console, backend sign-in settings, a leaked publishable key): [what-not-to-do.md](what-not-to-do.md).
