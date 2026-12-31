# Domains

Every Amplify Gen 3 app is served on a default `amplify.app` domain; a custom domain maps a name you own onto one environment. This covers both, the DNS modes, verification, redirects, and moving a domain between environments.

## The default `amplify.app` domain

Every app gets a default domain the moment it is created — the user sets nothing up, and it cannot be removed or renamed. Each environment and each deployment is reachable on its own `amplify.app` URL:

| URL | Points at | Shape |
|---|---|---|
| Production leader | the environment's active deployment | `<app>.amplify.app` |
| Preview leader | the environment's active deployment | `preview-<id>--<app>.amplify.app` |
| Custom-environment leader (e.g. `staging`) | the environment's active deployment | `env-<env>--<app>.amplify.app` (the name in lower case, other characters as `-`) |
| Deployment | one immutable deployment | `<deployment-id>--<app>.amplify.app` |

A **leader URL** is stable and always points at whatever deployment is currently active in that environment, so a promotion or rollback moves the leader with no URL change. A **deployment URL** is pinned to one immutable deployment and never moves; it keeps serving that deployment until the deployment ages out ([core-app.md](core-app.md#deployments)). Production's leader has no environment prefix, preview's is `preview-<id>`, and a custom environment's is `env-<env>` with no id, so anyone who knows the app and environment names can work out its URL: put unreleased work behind access control ([access-control.md](access-control.md)). `<app>` is the app name in lower case with other characters as `-`, plus a random suffix when another app already has that name.

**Always take the URL from CLI output** (`aws amplifygen3 deploy`, `aws amplifygen3 env get`), never build it from these patterns — the service assigns `<app>` and the `<id>`. The patterns are here only to read a URL you already have. What a leader is: [core-app.md](core-app.md) "Deployments".

## Custom domains

A custom domain maps a name you own (for example `www.acme.com`) onto one environment. It follows that environment's leader, so promotions and rollbacks update what the domain serves automatically — there is nothing to repoint. A domain is attached to exactly one environment at a time; put `www.acme.com` on `production` and a staging host such as `staging.acme.com` on `staging`.

Amplify Gen 3 provisions and renews the TLS certificate for the domain; the user does not supply or manage one.

### Adding a domain

```bash
# Add a subdomain to production (auto-detects Route 53 if a hosted zone exists in the account)
aws amplifygen3 domain add www.acme.com -e production

# Without -e the domain goes to preview, like every other command
aws amplifygen3 domain add test.acme.com

# Force a specific DNS management mode
aws amplifygen3 domain add www.acme.com -e production --dns-type manual
aws amplifygen3 domain add acme.com -e production --dns-type ns-delegation
```

`-e` defaults to `preview`; pass `-e production` (or another environment) explicitly for anything else. Both an apex (`acme.com`) and a subdomain (`www.acme.com`) can be added; a wildcard (`*.acme.com`) cannot: the CLI refuses it before calling the service, with `Wildcard domains are not supported. Provide a specific domain name instead of '*.acme.com'.` (exit 252). A name has at most 64 characters. The environment needs a deployment first: before one, `domain add` fails with `Could not resolve the environment alias for '<env>'` (exit 249).

### DNS modes

`--dns-type` picks who manages the DNS records. When it is omitted, Amplify Gen 3 auto-detects `route53` if a matching hosted zone exists in the account and otherwise falls back to `manual`.

| Mode | Who manages DNS | Behavior |
|---|---|---|
| `route53` | Amplify Gen 3 | Auto-detected when a hosted zone for the domain exists in the account. Records are created for you. |
| `ns-delegation` | Amplify Gen 3 | You delegate the domain's nameservers to Amplify Gen 3 at your registrar; it then manages all records. Never auto-detected — always pass `--dns-type ns-delegation`. |
| `manual` | You | Amplify Gen 3 prints the DNS records to add at your external provider. The domain stays unverified until those records resolve. |

In `manual` mode the records the CLI prints are the authoritative set — add them verbatim at your provider. Do not hand-write Route 53 records yourself in `route53` mode; Amplify Gen 3 creates them.

### Verifying and the certificate

A new domain is not live until DNS resolves and the certificate is issued. Check status or wait for it:

```bash
# One-shot status
aws amplifygen3 domain get www.acme.com

# Block until verification completes
aws amplifygen3 domain verify www.acme.com --watch --timeout 10m
```

`domain verify` prints the status and exits with it: `active` 0, `verifying` 10, `deleting` 11, `error` 255. `--watch` alone stops after 60 seconds in an agent or CI session and exits `10` while the domain is **still verifying** — that exit is "not done yet", not a failure. Pass `--timeout` with a real budget (for example `10m`) so the command waits for the outcome instead of timing out early; if that budget runs out first, it exits `255` (`Timed out waiting for <domain> to verify.`). Verification time is dominated by DNS propagation, which is outside Amplify Gen 3's control in `manual` mode.

A domain goes to `error` when its CAA records do not allow Amazon to issue the certificate, or when the certificate validation, the DNS records, the ownership proof or the nameserver delegation is not in place within 72 hours. `domain get` shows the reason as `Status detail`.

### Redirects

A domain can redirect to another domain of the app instead of serving the app — the common case is sending the apex to `www`. The target must already be an **active** domain of the app, so add and verify it first:

```bash
aws amplifygen3 domain add www.acme.com -e production
aws amplifygen3 domain verify www.acme.com --watch --timeout 10m
aws amplifygen3 domain add acme.com --redirect-to www.acme.com
```

A redirect domain has no environment: `--redirect-to` and `-e` cannot be combined. It returns an HTTP redirect to the target for every request (301 unless `--status-code` says otherwise) and does not serve the app's content itself. `domain edit <domain> --no-redirect -e <env>` turns a redirect back into a domain that serves an environment.

### Moving a domain between environments

```bash
aws amplifygen3 domain edit www.acme.com -e staging
```

`domain edit` re-attaches an existing domain to a different environment; the domain then follows that environment's leader. The certificate and verification are preserved across the move.

### Listing and removing

```bash
# Every domain on the app, with its environment and status
aws amplifygen3 domain list

# Remove a domain (destructive — confirm with the user first)
aws amplifygen3 domain remove www.acme.com --yes
```

`domain remove` is destructive. Any other domain of the app that redirects to it (such as an apex redirecting to `www`) is removed first; the removal runs in the background (`status: Deleting`), and the domain stops serving the app once it finishes. Ask the user before running it, naming those redirects; in an answer that gives the command, say before it that the removal is destructive and what stops serving, so the user confirms first. `--yes` skips the interactive prompt and is required in CI and other non-interactive shells. Removing a custom domain does not touch the default `amplify.app` domain, which always remains.
