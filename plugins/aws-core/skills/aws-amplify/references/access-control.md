# Access Control

Access control gates viewer access to your app's deployments. When enabled on an environment, unauthenticated visitors are redirected to sign in before they can view any gated deployment. It admits whoever the app's identity provider admits (narrowed by a claim rule, if any), and has no sign-up or user list of its own. It gates the website only, not the app's backend ([What access control does not cover](#what-access-control-does-not-cover)). Access control is managed entirely through the `access-control` subcommand (alias: `ac`) — there is no `env edit` or `app edit` flag for it, and no separate app-wide switch.

## Contents

- [CLI Commands](#cli-commands)
- [How It Is Structured](#how-it-is-structured)
- [Identity Provider](#identity-provider)
- [Enabling Access Control](#enabling-access-control)
- [Scope](#scope)
- [Access Rules](#access-rules)
- [Disabling Access Control](#disabling-access-control)
- [Viewing Configuration](#viewing-configuration)
- [Multi-Environment Targeting](#multi-environment-targeting)
- [Confirming a change](#confirming-a-change)
- [Common Workflows](#common-workflows)
- [What access control does not cover](#what-access-control-does-not-cover)
- [Access control or backend sign-in](#access-control-or-backend-sign-in)
- [Caching](#caching)
- [Limits](#limits)

## CLI Commands

```bash
# Enable access control on an environment
aws amplifygen3 access-control enable --env preview

# Disable access control on an environment (after the user confirms: it goes public)
aws amplifygen3 access-control disable --env preview

# Configure or replace the app's identity provider (app-scoped, no --env)
printf %s "$OIDC_CLIENT_SECRET" | aws amplifygen3 access-control edit --type oidc --issuer https://login.example.com --client-id 0oaabc123 --client-secret

# Configure the default team provider (IAM Identity Center)
aws amplifygen3 access-control edit --type team

# Edit scope or rule on an environment (env-scoped, with --env)
aws amplifygen3 access-control edit --scope all --env production

# Show app-level identity provider + list of AC-enabled envs
aws amplifygen3 access-control get

# Show env-level access control config
aws amplifygen3 access-control get --env preview

# List the environments that have access control, with each one's status
aws amplifygen3 access-control list

# Remove the identity provider config (rejected if any env still has AC enabled)
aws amplifygen3 access-control edit --clear

# Shorthand alias for all commands
aws amplifygen3 ac enable --env preview
aws amplifygen3 ac get --env production
```

## How It Is Structured

Access control operates at two levels:

1. **App-level identity provider** — Configured once via `access-control edit --type <team|oidc>` (no `--env`). Defines *how* users authenticate. Applies to all environments.
2. **Per-environment gating** — Enabled/disabled per environment via `access-control enable` / `disable`. Defines *what* is protected, with a scope and rule.

There is no app-wide switch. Each environment is independently enabled or disabled.

`access-control edit` decides by its flags. With a provider flag (`--type`, `--issuer`, `--clear`, ...) it configures the identity provider, and refuses `--env`, `--scope`, `--rule`, `--rule-conditions` and `--client-token`. Without one it changes only the scope, rule and conditions, of `preview` unless `--env` names others, and works only on an environment that already has access control on (otherwise it fails and points to `enable`). A bare `edit` fails with `Nothing to update.` (exit 252) and names `--type`.

## Identity Provider

Each app has exactly one identity provider: `team` (IAM Identity Center, the default and zero-configuration path) or `oidc` (Auth0, Okta, Cognito, Entra ID, Clerk, or any OpenID Connect provider). Configuring, replacing, and clearing it — client secret, callback URL, advanced OIDC flags — is in [identity-provider.md](identity-provider.md).

## Enabling Access Control

```bash
# Enable on preview (an identity provider must already be configured)
aws amplifygen3 access-control enable --env preview

# Enable on production with the active deployment kept public
aws amplifygen3 access-control enable --scope non-active --env production

# Enable with a claim-based rule
aws amplifygen3 access-control enable \
  --rule user-claims \
  --rule-conditions '[{"key":"email","operator":"ends-with","value":"@example.com"}]' \
  --env staging

# Enable on multiple environments at once and wait until active
aws amplifygen3 access-control enable --env preview --env staging --watch --timeout 10m
```

`enable` requires an app-level identity provider and never configures one. With none configured it fails, changes nothing, and tells you to run `aws amplifygen3 access-control edit --type <oidc|team> ...` first. For IAM Identity Center, run `aws amplifygen3 access-control edit --type team`; for OIDC, see [identity-provider.md](identity-provider.md).

`enable` also fails on an environment that already has access control on, or is still turning it on. Check `aws amplifygen3 access-control list` first: an environment that is not listed, `DISABLED` or `ENABLE_FAILED` takes `enable`; one that is `ENABLED`, `ENABLING`, `UPDATING` or `UPDATE_FAILED` takes `aws amplifygen3 access-control edit --env <env>` instead.

### Defaults on enable

| Option | Default |
|--------|---------|
| `--scope` | `all` (every deployment is gated) |
| `--rule` | `any-authenticated-user` |

## Scope

Scope determines which deployments in the environment require authentication:

| Scope | What is gated | When to use |
|-------|---------------|-------------|
| `all` | Every deployment, including the active leader | Private internal apps, preview environments |
| `non-active` | Only non-active deployment URLs; the active deployment is public | Production — serve traffic publicly while preventing indexing of old deployment URLs |

Change it with `access-control edit --scope <all|non-active> --env <env>` (see "Incident lockdown on production"). An edit that lets more people in (`--scope non-active`, a wider `--rule` or `--rule-conditions`, or another provider) takes effect with no prompt: get the user's yes first, saying who can then reach which deployments.

Nothing else takes an old deployment URL down: it keeps serving that deployment until the deployment ages out (an environment keeps at least its 50 newest succeeded deployments, and never expires one that an environment, branch or pull-request URL points at), and `deployment disable` removes only the branch or pull-request URLs that point at it ([core-app.md](core-app.md#deployments)). `--scope non-active` keeps those URLs private.

There is no password, path exemption or bypass token. On a gated deployment every request to the website, the app's API routes and requests with an `Authorization` header included, is redirected to sign in (the backend is not behind the gate: [What access control does not cover](#what-access-control-does-not-cover)), so a CI job or end-to-end test has no supported way to reach a gated URL. Run such tests against a deployment the scope leaves public (`--scope non-active` exempts the active deployment) or an environment without access control.

## Access Rules

Rules determine which authenticated users can view gated deployments:

| Rule | Description |
|------|-------------|
| `any-authenticated-user` | Anyone who signs in successfully can access the site. Default. |
| `user-claims` | Only users whose token claims match at least one condition can access. Requires `--rule-conditions`. |

`user-claims` needs an `oidc` provider: with the `team` provider, `enable` and `edit` refuse it with `USER_CLAIMS rules are not supported with IDC identity providers. Only ANY_AUTHENTICATED_USER is supported.` (exit 251). With `oidc`, a condition on a standard OIDC claim that the provider's discovery document does not list in `claims_supported` is refused too (`The identity provider does not issue these claims ...`, exit 251).

### Claim-based conditions

```bash
# Allow one email domain
aws amplifygen3 access-control edit \
  --rule user-claims \
  --rule-conditions '[{"key":"email","operator":"ends-with","value":"@example.com"}]' \
  --env preview

# Multiple conditions (a user who matches any one is allowed)
aws amplifygen3 access-control edit \
  --rule user-claims \
  --rule-conditions '[{"key":"email","operator":"ends-with","value":"@example.com"},{"key":"email","operator":"equals","value":"contractor@example.net"}]' \
  --env preview
```

| Operator | Matches when the claim |
|----------|------------------------|
| `equals` | is exactly the value (case-sensitive) |
| `contains` | contains the value anywhere |
| `begins-with` | starts with the value |
| `ends-with` | ends with the value |

Each condition is `key`, `operator`, and `value`, all required. A rule takes 1 to 25 conditions, and a user who matches any one of them is allowed. Conditions are OR-combined, not AND, so adding a condition widens access. Values are literal text: `*` is not a wildcard.

To allow an email domain, use `ends-with` with the value `@domain`. `contains @example.com` also matches `attacker@example.com.evil.net`.

A rule is only as strict as the provider's sign-in. `any-authenticated-user` admits everyone the provider signs in, so with a provider that lets anyone sign up (Auth0, Clerk, Cognito), turn self sign-up off first. Match `email` only when the provider verifies email addresses and users can't change them; otherwise match a group or a fixed ID the organization assigns, such as Microsoft Entra's `tid` (tenant) or `oid` (user), whose `email` claim Microsoft says not to use for authorization.

`--rule-conditions` fully replaces the condition list on each update. To add or remove a condition, pass the complete desired list. `access-control get --env` prints the conditions in the same `key`/`operator`/`value` form `--rule-conditions` accepts (lowercase keys, CLI operator spellings such as `ends-with`), so you can copy them from `get` straight back into `edit`/`enable`.

## Disabling Access Control

```bash
# Disable on a single environment
aws amplifygen3 access-control disable --env preview

# Disable on multiple environments at once
aws amplifygen3 access-control disable --env preview --env staging

# Disable and wait until each environment is off (in CI or an agent the
# wait stops after 60s unless you pass --timeout)
aws amplifygen3 access-control disable --env preview --env staging --watch --timeout 10m
```

Disable executes immediately — no confirmation prompt. Every deployment in the environment becomes publicly reachable again, so ask the user before running it; in an answer that gives the command, say before it that it does not prompt and that every deployment becomes public, so the user confirms first. It is a soft delete of the environment's access control config: the scope, rule, and conditions are cleaned up, so re-enabling requires specifying them again. The app-level identity provider is **not** affected — it persists so you can toggle AC on and off per env without re-entering the IdP setup. Disabling an environment that has no access control succeeds. By default the removal finishes in the background and the command does not wait; check the result with `aws amplifygen3 access-control list`, or pass `--watch` (with `--timeout`) to wait until each environment reaches the `DISABLED` terminal state, the way `enable --watch` waits.

## Viewing Configuration

### App-level view (no --env)

```bash
aws amplifygen3 access-control get
```

Shows identity provider status and a list of all AC-enabled environments with their scope, rule, and status.

Example output (the client secret is never printed):

```
App name:       my-app
Provider name:  AmplifyAccessControl
Type:           OIDC
Status:         ACTIVE
CreatedAt:      2026-06-24 14:20 UTC
UpdatedAt:      2026-06-24 14:20 UTC

Provider config:
  IssuerUrl:              https://login.example.com
  ClientId:               0oaabc123
  TokenType:              ID
  AuthorizationEndpoint:  https://login.example.com/oauth2/v1/authorize
  TokenEndpoint:          https://login.example.com/oauth2/v1/token
  GrantType:              CODE_WITH_PKCE
  RefreshTokenStrategy:   NO_SCOPE

Access control enabled on:
  ENV         SCOPE       RULE                    STATUS
  preview     all         any-authenticated-user  ENABLED
  production  non-active  any-authenticated-user  ENABLED
```

### Environment-level view (with --env)

```bash
aws amplifygen3 access-control get --env preview
```

Shows the environment's scope, rule, rule-conditions, status, and timestamps. On an environment that never had access control it exits 249 with `Access control is not enabled on environment '<env>' in app '<app>'.`; `aws amplifygen3 access-control list` shows which environments have it.

Example output:

```
Environment:      preview
Provider:         OIDC
Rule:             user-claims
Scope:            all
Status:           ENABLED
Rule conditions:  [{"key": "email", "operator": "ends-with", "value": "@example.com"}, {"key": "tenant", "operator": "equals", "value": "tenant-a"}]
EnabledAt:        2026-06-24 14:22 UTC
UpdatedAt:        2026-06-30 09:11 UTC
```

### List all AC-enabled environments

```bash
aws amplifygen3 access-control list
```

It lists each environment that has access control, with its status. One turned off shows `DISABLED` until its record is cleaned up, so read the `STATUS` column, not the row count.

## Multi-Environment Targeting

`enable`, `disable`, and env-scoped `edit` accept repeated `--env` flags (`--env preview --env staging`), as in the examples above. With no `--env`, `enable` and env-scoped `edit` act on `preview`; `disable` requires `--env`.

## Confirming a change

`enable` and env-scoped `edit` print what they change (scope, rule and conditions, each with its effect), then one line per environment:

| Line | Meaning |
|------|---------|
| `✓ <env>` | Done for that environment, even when another one failed: `enable` reached `ENABLED`, or `edit`'s new values are on the record. `enable` prints it only after a read shows `ENABLED`; a timeout or a capped `--watch` prints `…` instead. For `edit` after a capped `--watch` (exit `10`) it only means accepted |
| `✗ <env>: <reason>` | Failed for that environment |
| `… <env>: <message>` | Accepted and still in progress (`still provisioning after 3s`, a `--timeout` that ran out, or `still enabling` after `enable`'s capped `--watch`) |

Each environment is applied on its own: a failure on one does not stop the others. Re-run only the failed ones; `enable` fails on an environment that already has access control on.

The exit code is the verdict for the whole command: `0` when every environment is done, `10` when none failed but at least one is still provisioning, and an error code when any environment failed. `10` means "accepted, still provisioning", not a failure.

- Without `--watch`, the command checks for about 3 seconds. A scope change is usually done by then; a rule change often takes longer and ends in `10`. Then poll `aws amplifygen3 access-control get --env <env>` until its status is `ENABLED`. Do not re-run `enable` to wait: it is refused while the environment is still turning on. To wait inside the command, pass `--watch` on the first run.
- `--watch` waits for the outcome. A failure ends as `ENABLE_FAILED`, or `UPDATE_FAILED` with the previous rule still serving, and the reason is shown.
- In an agent or CI session `--watch` alone stops after 60 seconds. Stderr then says `Stopped waiting after 60s (CI or agent cap) ... still in progress`, and the command exits `10`. `enable` marks each environment it stopped waiting for with `…`; `edit` still prints `✓` for it. Pass `--timeout` with a real budget on that first run, for example `--watch --timeout 10m`.
- With `--output json`, `enable` and `disable` print one document instead of these lines, with each environment's `Status` (`SUCCEEDED`, `FAILED` or `IN_PROGRESS`) and the same exit code ([cli-json-output.md](cli-json-output.md#access-control-get-list-enable-disable)). `edit --env` prints its lines under `--output json` too, so read its result back with `access-control get --env <env>`.

`disable` prints that every deployment becomes public. Without `--watch` it returns once the removal is accepted (`✓` means accepted); check the result with `aws amplifygen3 access-control list`. With `--watch` it waits until each environment reaches `DISABLED` (or reports `DISABLE_FAILED`), and in an agent or CI session the wait stops after 60 seconds unless you pass `--timeout`, exiting `10` with a `…` line for each environment still in progress (the same semantics as `enable --watch`).

## Common Workflows

### Quick-start: gate preview to your org (two commands)

```bash
aws amplifygen3 access-control edit --type team          # app-level provider: IAM Identity Center
aws amplifygen3 access-control enable --env preview      # gate preview, --scope all by default
```

The `team` provider needs no OIDC setup, client secret, or callback URL. To gate with OIDC instead, see [identity-provider.md](identity-provider.md) "End-to-End Workflow".

### Incident lockdown on production

```bash
# Tighten production to gate every deployment (including active)
aws amplifygen3 access-control edit --scope all --env production

# When incident is resolved, restore normal behavior
aws amplifygen3 access-control edit --scope non-active --env production
```

## What access control does not cover

Access control gates the website, not the app's backend (the Data API and `/auth`). With it enabled, the backend still answers any request that carries the publishable key, a key meant for browser code, at `AMPLIFY_BACKEND_URL` in every environment. That URL is on a host of its own, not the site's or a custom domain's, and access control never covers it.

Grants and row level security decide what such a request can read or write ([backend-auth-grants-rls.md](backend-auth-grants-rls.md#row-level-security)). Don't rely on access control to keep backend data private, and don't tell the user it does.

## Access control or backend sign-in

Access control and the backend's sign-in are separate, and one app can use both.

| | Access control | Backend sign-in (`/auth`) |
|---|---|---|
| Who signs in | Whoever the app's identity provider admits (`team` or `oidc`) | The app's own users, through email and password, or Cognito or another social provider |
| Sign-up and user records | None; the identity provider holds the users | Sign-up at `/auth/sign-up/email`; users live in `auth."user"` |
| What it protects | The website's pages and assets | Rows, through grants and RLS policies on `auth.uid()` |
| Configured with | `access-control edit` and `enable` | `amplify.jsonc` `backend.auth`, which `deploy` sends and `local run` reads ([backend-auth-config.md](backend-auth-config.md)) |

Signing in at the gate does not sign the user in to the backend, and access control never passes the gate's identity to the backend. `auth.uid()` comes from the user JWT on the request: one from the backend's own `/auth`. So an RLS policy cannot key on the person who passed the gate. Use access control to keep a site private to the people the identity provider already holds, and the backend's sign-in for the app's own user accounts. When an app uses both, its users sign in to each.

## Caching

Pages served behind access control are **not cached**. Every page request is authorized, and the gate sends each allowed response with `Cache-Control: private, no-store`. If you disable access control on an environment, normal caching behavior resumes on the next deployment. Right after `enable` prints `✓`, the CDN can still serve a page it cached before, without sign-in, for a while (about 30 seconds when measured). So before you tell the user the site is private, run `curl -sI https://<env-host>/` and see the `302` to sign-in.

## Limits

When access control is enabled, your site supports up to **200 TPS** of authorization checks. A signed-in visitor's authorization decision is cached for up to 5 seconds, so the limit counts new checks, not page requests. Above that rate, a request that needs a new check can fail with HTTP 500. Plan for this when enabling access control on production environments — particularly during incident lockdown, when all production page traffic flows through the gated path. Lockdown does not close the backend (see [What access control does not cover](#what-access-control-does-not-cover)).
