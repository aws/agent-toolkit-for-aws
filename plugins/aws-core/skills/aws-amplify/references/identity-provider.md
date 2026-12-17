# Identity Provider Configuration

Each app has exactly one identity provider, configured at the app level (no `--env`, applies to every environment) through `aws amplifygen3 access-control edit --type <team|oidc>`. There is no separate `identity-provider` subcommand. Per-environment gating (enable, disable, scope, rules) is in [access-control.md](access-control.md).

This provider is access control's. Sign-in to the app's backend, with a Cognito user pool or another social provider, is set separately in `amplify.jsonc` `backend.auth`: [backend-auth-config.md](backend-auth-config.md).

## Contents

- [Two Provider Types](#two-provider-types)
- [OIDC Setup](#oidc-setup)
- [Provider-Specific Examples](#provider-specific-examples)
- [Advanced OIDC Options](#advanced-oidc-options)
- [Team Provider (IAM Identity Center)](#team-provider-iam-identity-center)
- [End-to-End Workflow](#end-to-end-workflow)

## Two Provider Types

| Type | Description | Configuration |
|------|-------------|---------------|
| `team` (default) | IAM Identity Center — gates access to your AWS org. Zero-config path. | `aws amplifygen3 access-control edit --type team` |
| `oidc` | Bring your own OpenID Connect provider (Auth0, Okta, Cognito, Entra ID, Clerk, or any provider implementing OpenID Connect). | `aws amplifygen3 access-control edit --type oidc --issuer <url> --client-id <id> --client-secret` |

## OIDC Setup

### Prerequisites

Before configuring OIDC, you need from your identity provider:

1. **Issuer URL** — The OIDC issuer (e.g., `https://dev-123456.okta.com`, `https://login.microsoftonline.com/{tenant}/v2.0`)
2. **Client ID** — The OAuth client/application ID
3. **Client secret** — The OAuth client secret, supplied with the `--client-secret` flag via a hidden prompt or piped stdin

You must also add the Amplify Gen 3 callback URL to your provider client's **Allowed Callback URLs** (or equivalent). It is one URL for every app and environment, not a path under your app's URL: `https://auth.amplify.app/callback`.

### Basic OIDC configuration

```bash
# Pipe the client secret on stdin: an agent or CI session refuses the hidden prompt
printf %s "$OIDC_CLIENT_SECRET" | aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://login.example.com \
  --client-id 0oaabc123 \
  --client-secret
```

Pass the `--client-secret` flag to supply the client secret. It is a boolean flag that collects the secret via a hidden prompt at a terminal (like `aws amplifygen3 var set --secret`) or from piped stdin, so the value is never placed on the command line. Never ask the user to paste it into the chat: they type it at the hidden prompt or pipe it in their own shell, or you pass `--client-secret-arn`. `--type oidc` requires `--issuer` and `--client-id`, plus either `--client-secret` or `--client-secret-arn`. Amplify Gen 3 stores the secret in AWS Secrets Manager, and the value never appears in shell history or CI logs.

### Viewing current configuration

`aws amplifygen3 access-control get` (no `--env`) shows the provider, its status, and the environments it gates — sample output in [access-control.md](access-control.md) "Viewing Configuration".

### Replacing a provider

Replacement is asynchronous with atomic cut-over. The previous config keeps serving traffic until the new one is fully active; `--watch` blocks until it is. In an agent or CI session `--watch` alone stops after 60 seconds and exits `10` while the replacement is still in progress, which is not a failure: pass `--timeout` (for example `--watch --timeout 10m`), or re-check with `aws amplifygen3 access-control get` until its `Status:` line reads `ACTIVE`. A replacement that fails shows `ROLLED_BACK` with a `Status reason:`, and the previous provider keeps serving.

The service replaces a provider in place only with an OIDC one: it never takes a team (Identity Center) provider over an existing one, OIDC or team, so a team provider's `--group-id` or `--instance-arn` can't be changed in place either. To move to Identity Center (team), or to change the team provider, first disable access control on every environment and wait until `aws amplifygen3 access-control list` shows none enabled (disable finishes in the background), then clear the current provider with `aws amplifygen3 access-control edit --clear`, then configure the team provider with `aws amplifygen3 access-control edit --type team`, then re-enable access control on each environment with `aws amplifygen3 access-control enable --env <env>`. Each environment is public from its disable until it is enabled again, so agree the window with the user first. Disabling also clears each environment's scope, rule and conditions, and `enable` defaults to `--scope all` and `--rule any-authenticated-user`: record them first with `aws amplifygen3 access-control get --env <env>` and pass the same scope when you re-enable. The team provider takes only `any-authenticated-user` (`enable` refuses `user-claims` with it), so a gate that used claim conditions cannot keep them.

```bash
# Replace and block until the new provider is ready (the client secret is required every time)
printf %s "$OIDC_CLIENT_SECRET" | aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://new-provider.example.com \
  --client-id 0oadef456 \
  --client-secret \
  --watch --timeout 10m
```

### Removing the identity provider

```bash
# Disable AC on every environment first, after the user confirms (each one goes public)
aws amplifygen3 access-control disable --env preview
aws amplifygen3 access-control disable --env production
aws amplifygen3 access-control list    # disable finishes in the background: wait until none shows as enabled
aws amplifygen3 access-control edit --clear
```

`--clear` is rejected if any environment still has access control enabled. Clearing the provider never turns access control off by itself; disable every environment first (`aws amplifygen3 access-control list` shows which ones have it on).

## Provider-Specific Examples

Every OIDC provider takes the same command; only the issuer URL and client ID differ:

```bash
printf %s "$OKTA_CLIENT_SECRET" | aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://your-org.okta.com \
  --client-id 0oa1234567890 \
  --client-secret
```

| Provider | `--issuer` | `--client-id` |
|---|---|---|
| Okta | `https://your-org.okta.com` | The app integration's client ID |
| Auth0 | `https://your-tenant.auth0.com` | The application's client ID |
| Microsoft Entra ID (Azure AD) | `https://login.microsoftonline.com/{tenant-id}/v2.0` | The app registration's client ID |
| Amazon Cognito | `https://cognito-idp.<region>.amazonaws.com/<user-pool-id>` (e.g. `https://cognito-idp.us-east-1.amazonaws.com/us-east-1_AbCdEfGhI`) | The app client ID |

## Advanced OIDC Options

Most providers work with the defaults. Use these flags only when your IdP requires non-standard configuration:

```bash
printf %s "$OIDC_CLIENT_SECRET" | aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://login.example.com \
  --client-id 0oaabc123 \
  --client-secret \
  --token-type access \
  --grant-type code-with-pkce \
  --refresh-token-strategy no-scope \
  --authorize-request-param prompt=select_account
```

| Flag | Default | When to use |
|------|---------|-------------|
| `--token-type <id\|access>` | `id` | IdP carries claims on the access token, not the ID token |
| `--authorization-endpoint <url>` | Auto-discovered | The endpoint in the IdP's `.well-known/openid-configuration` is wrong |
| `--token-endpoint <url>` | Auto-discovered | Same as above |
| `--grant-type <code\|code-with-pkce>` | `code-with-pkce` | IdP doesn't support PKCE (rare) |
| `--refresh-token-strategy <offline-access-scope\|no-scope>` | `no-scope` | `offline-access-scope` when the IdP issues refresh tokens only for the `offline_access` scope (Okta, Auth0, Entra ID); without it, visitors sign in again each time their token expires |
| `--authorize-request-param <key=value>` | — | Tenant selection, prompt overrides (repeatable) |
| `--token-request-param <key=value>` | — | Extra form params on token exchange (repeatable) |
| `--client-secret-arn <arn>` | — | Read the client secret from an existing Secrets Manager secret (skip the prompt) |
| `--token-validation <aud>` | — | Expected `aud` value of the token (repeatable, up to 10) |

The issuer must answer `.well-known/openid-configuration` within 3 seconds, even when both endpoints are passed; otherwise `edit` fails with `OIDC discovery failed for issuer '<url>'` (exit 251). The endpoints must be public HTTPS addresses, not private, link-local or internal ones.

### Bring your own Secrets Manager secret

For teams that manage secrets externally (custom rotation, cross-account, IaC):

```bash
aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://login.example.com \
  --client-id 0oaabc123 \
  --client-secret-arn arn:aws:secretsmanager:us-east-1:123456789012:secret:my-oidc-secret
```

This skips the interactive prompt. The CLI reads the secret's value once (it needs `secretsmanager:GetSecretValue` on it) and sends the value, not the ARN, so after rotating the secret, re-run `access-control edit` with the same `--client-secret-arn`.

## Team Provider (IAM Identity Center)

The team provider is the zero-configuration path for AWS Organizations customers whose account has an IAM Identity Center instance. With none, `access-control edit --type team` fails with `Could not automatically configure IAM Identity Center: no Identity Center instance was found for this account.` (exit 251; its `instanceArn` and `groupId` are the `--instance-arn` and `--group-id` flags, and only both together skip that lookup): set up Identity Center first, or use an OIDC provider. On an app that already has a provider, clear it first (above).

```bash
# Uses the account's Identity Center instance (a bare `access-control edit`, with no --type, fails with Nothing to update)
aws amplifygen3 access-control edit --type team

# Restrict to a specific group
aws amplifygen3 access-control edit --type team --group-id 12345678-1234-1234-1234-123456789012

# Specify a non-default instance
aws amplifygen3 access-control edit --type team --instance-arn arn:aws:sso:::instance/ssoins-1234567890abcdef
```

No client secret or OIDC endpoints needed. Users authenticate through IAM Identity Center's existing sign-in experience.

## End-to-End Workflow

### OIDC provider + gated preview

```bash
# 1. Configure the identity provider (app-level, once)
printf %s "$OIDC_CLIENT_SECRET" | aws amplifygen3 access-control edit \
  --type oidc \
  --issuer https://login.example.com \
  --client-id 0oaabc123 \
  --client-secret

# 2. Enable access control on environments
aws amplifygen3 access-control enable --env preview
aws amplifygen3 access-control enable --scope non-active --env production

# 3. Verify
aws amplifygen3 access-control get
```

For the team provider, see [access-control.md](access-control.md) "Quick-start: gate preview to your org (two commands)". In both, the provider step is required: `enable` fails with no identity provider configured.
