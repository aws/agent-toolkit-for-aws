# Routes: Rewrites, Redirects, SPA Deep Links

`routes` in `amplify.jsonc`: no `status` is a rewrite, `301`/`302`/`307`/`308` a redirect, the first match wins. For a single-page app, set `"spa_fallback": "/index.html"`, never a `"/*"` route, which also answers the scripts and styles; redirect a whole domain with a domain redirect.

`routes` maps a path pattern to `{ "to": "<path>", "status": <code> }`. No `status` (or `200`) is a **rewrite**: the request is served from `to` and the URL does not change. `301`, `302`, `307` or `308` is a **redirect**. Any other status, a route with no `to`, an empty or blank `to`, or an ARN in `to` fails the deploy. A rewrite's `to` must be a path in the app: an absolute URL is accepted but not fetched from that site, so use a redirect for another site. Route changes take effect on the next deploy.

- **Patterns:** `*` matches any characters, `/` included; `:name` matches exactly one non-empty path segment; everything else is literal, and the pattern must match the whole path. A pattern starts with `/`. `/blog/:slug` matches `/blog/a` but not `/blog/a/b`. A literal `*` or `:name` cannot be written. At most 100 routes; the first match in file order wins.
- **`to` is used as written:** `*` and `:name` are not substituted into it, and a redirect does not carry the request's query string over. A redirect's `to` can be a path or an absolute URL. So `"/blog/:slug": { "to": "/posts/:slug", "status": 301 }` sends every old link to the literal `/posts/:slug`, a 404 (the access log's web lines show that `path`). To keep the segment, redirect in the framework, which sees the path (Next.js `redirects()` in `next.config` with `:slug`, or middleware), or write one route per old path; check that `curl -sI` shows the `location` you expect.
- **Per environment:** `env.<name>.routes` replaces the root `routes` for that environment; the two are not merged, so repeat any root rule the environment still needs.
- **Routes are matched before the built files and the framework's own pages**, against the request path only: not the query string, and not the target of another rewrite. `"/*": { "to": "/index.html" }` also answers `/assets/*.js` and `/favicon.svg` with the HTML page, and the app loads blank.

**A single-page app with client-side routing** (React Router, Vue Router): a direct visit or a reload on `/projects/42` returns a plain-text `Not Found` until the app has a fallback. Set `spa_fallback` at the top level of `amplify.jsonc`, beside `name` and `deploy`:

```jsonc
{
  "name": "my-app",
  "deploy": { "install": "npm ci", "build": "npm run build", "output_directory": "dist" },
  "spa_fallback": "/index.html"
}
```

- A path whose last segment has no `.` and that matches no built file is served `/index.html` with a 200; the URL does not change, so the app sees the route that was opened. This covers routes the app adds later.
- Built files and `routes` still come first, and a missing file with an extension (`/assets/old.js`) keeps its 404. So a client route with a `.` in its last segment (`/users/jane.doe`) gets the 404: add a `routes` rewrite for it.
- It takes effect on the next deploy. `local init` and `local backend add` drop it when they rewrite `amplify.jsonc`, as they drop root `routes`: put it back after them.

Per-route rewrites also work, `"/settings": { "to": "/index.html" }`, with both `/projects` and `/projects/*` for a section (`/projects/*` does not match `/projects` itself), but each route the app adds later needs a line. Use a rewrite (no `status`, or `200`), not a redirect: a redirect changes the URL to `/index.html`, so the app no longer sees the route that was opened.

To redirect a whole domain (apex to `www`), use a domain redirect ([domains.md](domains.md) "Redirects"), not `routes`.

## Response Headers

`amplify.jsonc` has no headers setting, and `routes` cannot set one: set headers in the framework. Next.js `headers()` in `next.config` and Nuxt `routeRules` `headers` (or `cors: true`) are applied at the edge, static files and optimized images included; a Next.js `headers()` rule with `has` or `missing` is skipped, with a build warning naming it, so set a conditional header in middleware. Astro middleware and the SvelteKit `handle` hook reach server-rendered responses only (with the Astro adapter's `middlewareMode: "edge"`, every response). A static site with none of these frameworks cannot set response headers.

On the app's `amplify.app` hosts the CDN adds `Strict-Transport-Security: max-age=47304000` and `X-Content-Type-Options: nosniff` to a response that has none (a value the app sets wins), and removes `X-Powered-By` and `Server`. It adds no `Content-Security-Policy` or `X-Frame-Options`: set those in the framework.

## Custom Domains

Every app is served on a default `<app-name>.amplify.app` domain. A custom domain maps a name you own onto one environment and follows that environment's leader, so promotions and rollbacks update it automatically. A custom domain serves the site only: the app's backend stays on its own host, at `AMPLIFY_BACKEND_URL` ([backend-endpoint.md](backend-endpoint.md#calling-a-deployed-backend)).

## See also

[integration-overview.md](integration-overview.md) for integrations (existing AWS resources or other services, exposed to the app as environment variables, IAM included), and [domains.md](domains.md) for the default `amplify.app` domain and custom domains (a custom domain follows its environment's leader).
