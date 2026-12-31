# Sign-in Configuration: amplify.jsonc backend.auth

Sign-in settings are `amplify.jsonc` `backend.auth`, which `local run` reads and `deploy` sends. A block replaces the defaults whole, so keep `"emailAndPassword": {"enabled": true}` in it; list in `trustedOrigins` every frontend origin Amplify does NOT host (the app's own domains are trusted without one; never `"*"`); a secret is only a `${env:NAME}` reference. `env get` reads back what a deployed environment runs.

`amplify.jsonc` is JSON with `//` and `/* */` comments and no trailing commas: the local stack reads the whole file, and `local run` refuses one with a trailing comma anywhere (`invalid_config`, `not valid JSONC`). The local stack and every deployed environment read the same `auth` block. `local run` and `deploy` check the root block against the auth config's rules. `local run` does so before it starts anything: a file that doesn't parse stops it with `invalid_config`, and a block that breaks a rule (an unknown key, a `${secrets:NAME}` reference, `"*"` in `trustedOrigins`) with `invalid_auth_config`, naming the key. `deploy` does so before it creates or uploads anything, and stops with `backend.auth in amplify.jsonc is not valid, so nothing was deployed:` and one line per problem (exit `252`), such as `bogusKey: is not a known member` with the members it accepts. `local init` writes none: without `backend.auth` the backend uses the default settings, with email/password sign-in **enabled** (a deployed one uses its stored config, if any: below). **A `backend.auth` you write replaces those defaults whole**, on the local stack and deployed: what it leaves out is not taken from them (a setting with its own built-in value still gets it: an omitted `minPasswordLength` is 8), so keep `"emailAndPassword": {"enabled": true}` in every `auth` object (an `env.<env>.backend.auth` too). Without it, sign-up answers `EMAIL_PASSWORD_SIGN_UP_DISABLED` and sign-in `EMAIL_PASSWORD_DISABLED`. Set `appName`: without it users see `App`. The local stack reads the root `backend.auth` at boot, so re-run `aws amplifygen3 local run` after editing ([local run](backend-local-run.md), "Config changes"). A block the auth server still rejects at boot stops a first start with `stack_exited`, quoting its error; on a running stack the change is refused with `config_not_applied` and the stack keeps the previous config.

```jsonc
// amplify.jsonc
{
  "name": "my-app",
  "backend": {
    "auth": {
      "appName": "Acme Notes",           // shown to end users; 3-64 printable ASCII, no ":" (backend-auth-signup-email.md)
      "emailAndPassword": {
        "enabled": true,
        "minPasswordLength": 12,         // 6-20, default 8
        "maxPasswordLength": 128         // 8-128, default 128
      },
      "trustedOrigins": [  // CORS + redirect allow-list; max 100; each needs a scheme
        "https://app.example.com"
        // "https://*.example.com" is allowed, "https://*.vercel.app" is not (below); add a wildcard only when every subdomain should be trusted
        // (a redirect sign-in hands a browser client its session only on an exact entry, not a wildcard)
        // never "*": it is refused
      ],
      "socialProviders": {
        "cognito": {  // all five keys required
          "clientId": "abc123",
          "clientSecret": "${env:COGNITO_CLIENT_SECRET}",
          "domain": "auth.example.com",
          "region": "us-east-1",
          "userPoolId": "us-east-1_AbCdEf"
        },
        "google": {  // apple, discord, facebook, github, linkedin, microsoft, slack, spotify, twitter: the same two keys (apple also takes an optional appBundleIdentifier, microsoft tenantId)
          "clientId": "123-abc.apps.googleusercontent.com",
          "clientSecret": "${env:GOOGLE_CLIENT_SECRET}"
        }
      }
    }
  }
}
```

- **Generic OAuth/OIDC providers**: `"plugins": { "genericOAuth": { "providers": [{ "providerId": "okta", "clientId": "...", "clientSecret": "${env:OKTA_SECRET}", "discoveryUrl": "https://<idp>/.well-known/openid-configuration" }] } }` (or `authorizationUrl` + `tokenUrl`); sign in with `auth.signIn.social({ provider: 'okta' })`, callback `<endpoint>/auth/callback/okta`.
- **A deployed backend already trusts the origins Amplify hosts for the app, with or without `trustedOrigins`.** Every `deploy` sends the environment's current domains (its `Visit:` URL, custom domains and recent preview URLs, this one's included) to its backend, which adds them to whatever `trustedOrigins` holds; another environment's site isn't. Setting up or removing a custom domain sends them too, without a deploy. So for a CORS error from a site Amplify hosts, read the request's `Origin` header rather than adding it ([backend-troubleshooting-auth.md](backend-troubleshooting-auth.md)).
- **`trustedOrigins` is for origins Amplify does not host:** a dev server you start yourself, a site hosted elsewhere, or any other origin that calls this backend from a browser. The backend's own origin is trusted with or without a list. `local run` trusts the dev server it starts without an entry, so list a localhost origin only for one you start yourself, and keep it off production with an `env.production.backend.auth` of its own.
- The Managed Sign-in Page takes a `redirectUri` on the `Visit:` URL, a custom domain or a recent preview URL without an entry; any other needs its exact origin listed: in token mode the session goes back only to an exact entry ([sign-in](backend-auth-signin.md#managed-sign-in-page)).
- **`deploy` refuses a wildcard over hosts others own** in `trustedOrigins` or `plugins.passkey.origins`: `https://*`, `https://*.com`, a public suffix (`https://*.vercel.app`), `https://*.amplify.app` (one app's `https://*--<app-id>.amplify.app` is allowed), `*.amplifyapp.com`, `*.cloudfront.net`, an IP address, or the backend's own domain. The deployment fails with `CONFIG_RETRIEVAL_FAILED`: `auth config is not valid: trustedOrigins[0] "https://*.vercel.app" is refused: ...`. List each such origin exactly. A backend holding one already, and the local stack, drop it at start.
- **Secrets never go in `backend.auth`.** `clientSecret` takes only a `${env:NAME}` reference; put `NAME=value` lines in `.secrets/client_secrets.env` (gitignored). `local run` refuses to start with `missing_client_secret` if a referenced name is absent.
- **`deploy` sends the environment's auth settings to its backend:** `amplify.jsonc` `backend.auth` (an `env.<env>.backend.auth` block wins for that environment; the local stack reads only the root block), and the backend applies them. With no `backend.auth`, a config stored with `env edit --env <env> --auth-config <file>` applies; with neither, the backend keeps the settings it runs (a new one starts on the defaults). To go back to the defaults, deploy `"auth": {}`, or store an empty file with that command, then deploy. The path must be a regular file, not a pipe (`<(...)`, `/dev/stdin`).
- **Read back what a deployed environment runs** with `aws amplifygen3 env get --env <env>`: its `Applied backend config (branch '<name>')` block holds the auth settings the serving deployment sent, `trustedOrigins` among them (`AppliedBackendConfig.Auth` with `--output json`), and `Stored backend config` what `env create` or `env edit` stored. A setting the service did not report shows `(not reported)`.
- **Secrets on a deployed backend come from the environment's BACKEND variables.** `.secrets/client_secrets.env` stays local: for each `${env:NAME}` the auth settings reference, run `printf %s "$VALUE" | aws amplifygen3 var set NAME --secret --scope BACKEND --env <env>` (or `aws amplifygen3 var upload .secrets/client_secrets.env --scope BACKEND --secrets <NAME1,NAME2> --env <env>`, every name in the file, comma-separated), then deploy. A deploy that leaves a referenced name without a value is refused. `var download` writes a secret with an empty value, so a secret goes from the environment to the local file only by hand.
