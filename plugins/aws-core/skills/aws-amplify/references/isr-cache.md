# ISR Cache Management

Incremental Static Regeneration (ISR) lets a deployment serve cached, statically rendered responses that are rebuilt on demand instead of on every request. Amplify Gen 3 maintains an ISR data cache per deployment, and the `aws amplifygen3 cache` command group manages it by cache tag — the same tags your application attaches to pages and data (e.g. Next.js `revalidateTag` tags).

## CLI Commands

```bash
# Mark matching cache entries stale (stale-while-revalidate).
# The next request serves the stale response while a background rebuild runs.
aws amplifygen3 cache revalidate --tag posts

# Drop matching cache entries (cold-cache).
# The next request rebuilds each dropped entry from scratch.
aws amplifygen3 cache purge --tag posts

# Scope with multiple tags (entries matching ANY supplied tag are affected)
aws amplifygen3 cache revalidate --tag posts --tag authors --tag nav

# Target a specific environment's active deployment (default: preview)
aws amplifygen3 cache revalidate --tag posts -e production

# Target a specific deployment by id
aws amplifygen3 cache purge --tag posts -d lq30ykfxm1

# Revalidate with a custom expiration period (seconds)
aws amplifygen3 cache revalidate --tag posts --expiration-period 3600
```

## Purge vs Revalidate

Both commands scope by `--tag` and target one deployment. The difference is what a matched entry does on its next request:

| | `revalidate` | `purge` |
|---|---|---|
| Entry state after the command | Stale | Dropped (cold cache) |
| Next request serves | The previous (stale) response immediately, while a background rebuild runs | Nothing cached — the request waits for a full rebuild |
| User-visible latency | None (stale-while-revalidate) | First request per entry pays the rebuild cost |
| Next.js call that does the same | `revalidateTag(tag, "max")` or another cache profile (Next.js 16.2 and later) | `updateTag(tag)`, or `revalidateTag(tag)` with no profile; before Next.js 16.2, every `revalidateTag` |
| When to use | Routine content updates where serving slightly stale data briefly is fine | Must-not-serve situations: wrong price published, leaked data, legal takedown |

Prefer `revalidate` for day-to-day cache refreshes. Reach for `purge` only when the cached content must never be served again.

`purge` clears one deployment's ISR data cache, in `preview` unless `-e` names the environment. It does not clear the CDN cache in front of the environment's domain, or an older deployment that still serves at its own URL. For leaked data, also deploy (or roll back to) a version without it, since each switch purges the CDN cache for the environment's domain, best-effort. Then check with `curl -sI <environment-url>` that the old `ETag` is gone before telling the user it is fixed ([deployment-rollback.md](deployment-rollback.md#rollbacks)).

## Options

Both commands accept:

| Option | Description |
|--------|-------------|
| `--tag <value>` | Cache tag scoping the operation. Repeatable: 1 to 128 tags, each 1 to 256 characters. **At least one `--tag` is required.** Entries matching any supplied tag are affected. |
| `-e, --env <name>` | Environment whose active deployment is targeted when `--deployment-id` is omitted, and the one a `--deployment-id` must belong to (default: `preview`). |
| `-d, --deployment-id <id>` | Target a specific deployment of the `--env` environment (exactly 10 lowercase alphanumeric characters). Bypasses active-deployment resolution. |
| `-a, --app <name>` | App override. Defaults to resolution from `amplify.jsonc` / `package.json` / current directory. |

`revalidate` only:

| Option | Description |
|--------|-------------|
| `--expiration-period <seconds>` | Optional integer from 0 to 31536000 (one year), sent to the service as `ExpirationPeriodSeconds`: how long the stale content can still be served while it rebuilds; after that, a request waits for the fresh copy, and with 0 stale content is never served. Omitted from the request when not supplied. `purge` rejects this option as unknown. |

## Deployment Targeting

- With `-d/--deployment-id`, the CLI validates the id format locally, confirms it is a deployment of the `-e` environment, and targets it directly. A missing deployment, or one of another environment, errors with the id named (exit 249, resource not found).
- Without `-d`, the command targets the environment's **leader**, the deployment it serves (default environment `preview`).
- If the environment has no active deployment, the command fails: `No active deployment found for environment '<env>'. Deploy to this environment or target a specific deployment with --deployment-id.`

## Output and Semantics

On success each command confirms **submission**, naming the resolved deployment and tag count:

```text
→ Revalidate submitted for deployment 'lq30ykfxm1' (2 tags).
```

```text
→ Purge submitted for deployment 'lq30ykfxm1' (1 tag).
```

Things to know:

- **Asynchronous.** The service accepts the request and processes it; the CLI returns immediately and does not wait for rebuilds to complete.
- **Idempotent and safe on no-ops.** Purging when nothing matches, or revalidating entries that are already stale, changes nothing and exits 0.
- **Tags pass through unchanged.** No case-folding or normalization — tags must match exactly what the application set.
- **Validation is local and fail-fast.** Bad tags, a malformed deployment id, or a negative or fractional expiration period are rejected before any request reaches Amplify, leaving the cache untouched; an expiration period above 31536000 is refused by the service.

Running `cache revalidate` from CI/CD after a data import does what `revalidateTag(tag, "max")` does in a Next.js 16.2+ app, and `cache purge` does what `updateTag(tag)` does. During a gradual rollout, `-d <canary-deployment-id> -e <env>` targets the canary instead of the environment's active deployment (see [gradual-deployment.md](gradual-deployment.md) for finding its id).

## What the Edge Caches

The app's `Cache-Control` decides what the edge stores: `s-maxage` is how many seconds it keeps a response, and `stale-while-revalidate` lets it serve that copy while a fresh one renders (frameworks set both for prerendered and ISR pages). It never stores a response sent with `private` or `no-store`, or one that sets a cookie. Cookies are not part of the cache key: a stored response goes to every visitor, whatever cookies they send, so a response that depends on who is signed in must send `Cache-Control: private, no-store`. To store one copy per combination of cookies, set `cache_key` at the top level of `amplify.jsonc`:

```jsonc
"cache_key": { "cookies": { "include": ["*"] } }
```

`["*"]` keys on every cookie, which lowers the hit rate; `[]`, like no `cache_key`, keys on none. No other value is accepted, so single cookies cannot be named. It takes effect on the next deploy, and `local init` and `local backend add` drop it when they rewrite `amplify.jsonc`, as they drop root `routes`: put it back after them.

Pages behind access control are not cached, so the cache commands have nothing to act on there. See [access-control.md](access-control.md) "Caching".
