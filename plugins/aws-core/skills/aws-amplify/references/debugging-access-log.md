# Access Log: Web and Backend Lines

The access log's web lines (pages, files, server routes) and backend lines (`/rest`, `/auth`), field by field, with the filters that find a failing call. The debugging workflow, sampling and correlation are in [debugging.md](debugging.md).

## Access log: web lines

**Holds** one line per request to the app's host (pages, assets, server routes), whether the cache or the app answered, including requests the app's own server code makes to it. Sampled per request ([Sampling and delay](debugging.md#sampling-and-delay)).

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.surface = "web" && $.status_code >= 400 }'
```

| Field | Meaning |
|---|---|
| `surface` | `web` |
| `status_code` | The status sent to the client, a number: `{ $.status_code >= 400 }` |
| `method`, `host`, `path` | The request; `path` has no query string and keeps its case (files are served by their exact name) |
| `query_string` | The query as sent, not redacted |
| `referer` | The page that asked for this file |
| `user_agent` | The browser or client; `node` for the app's own server code |
| `client_ip`, `client_country` | Where the request came from |
| `content_type` | The response's `Content-Type`: `text/html` for a script means a rewrite answered it with a page |
| `cache_status` | `Hit`, `Miss`, `RefreshHit`, `Redirect`, or `Error` for a request the CDN refused |
| `time_taken_ms` | From the end of routing, Next.js middleware included, to the last byte, in milliseconds: the middleware's time is left out unless it answered the request itself or failed (its `500`) |
| `time_to_first_byte_ms`, `origin_first_byte_latency_ms` | To the first byte, from the same point; and from when the request went to the app (or its storage) |
| `request_bytes`, `response_bytes` | Bytes in and out |
| `request_id` | The response's `x-amz-cf-id` |
| also | `event_timestamp` (epoch ms), `protocol`, `edge_location` |

So slow middleware that lets a request through is not in these times: a page the client waited seconds for can log a few milliseconds. A request the platform cuts off at its time limit still has a web line: Next.js middleware at about 10 seconds, with a `500` and an empty body, and a function at about 60 seconds, with a `502` whose page says "504 Gateway Timeout".

A middleware that awaits a slow outbound call hits that limit: bound the call or move it out of middleware, rather than drop the dependency ([Timeout Issues](troubleshooting-runtime.md#timeout-issues)).

## Access log: backend lines

**Holds** one line per `/rest` (Data API) or `/auth` call, including refused calls: who called, with which credential, what it answered and why it failed. Same log as the web lines, with `surface` `backend`.

```bash
aws amplifygen3 logs get --log-type access -e production --since 30m \
  --filter '{ $.surface = "backend" && $.status_code >= 400 }'
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.request_id = "<x-request-id>" }'
```

Sampled at the environment's access rate, except the rate-limited auth routes, kept at any rate above 0 ([Sampling and delay](debugging.md#sampling-and-delay)).

| Field | Meaning |
|---|---|
| `surface` | `backend` |
| `branch` | The backend branch that answered, by its name ([Correlate](debugging.md#correlate-lines-across-logs)) |
| `trace_id` | The call's correlation id: its `x-request-id`, or the page id the server code forwarded ([Correlate](debugging.md#correlate-lines-across-logs)) |
| `request_id` | The call's own id, the response's `x-request-id` header and the SDK's `error.requestId` |
| `method`, `path`, `query_string`, `status_code` | The call (`/rest/<table>`, `/auth/sign-in/email`) and the response's status, a number. `query_string` is as sent (cut at 2,048 bytes), but a `token`, `code`, `otp`, `state` or `hash` value reads `***` |
| `error_reason` | Why a call failed. A 4xx the backend answered: a Postgres or PostgREST code (`42501`, `PGRST205`), an auth code (`EMAIL_NOT_VERIFIED`) or `WRITE_CONFLICT` (below). A refused credential: `invalid_token` (a key or JWT the backend refuses, an expired JWT included), `malformed` (a bearer that is not a token), `expired` (a publishable key past its expiry; an expired AWS credential reads `invalid_token`). A rate-limited auth route's 429: `RATE_LIMITED`. A platform throttle's 429 or a 5xx: `throttled`, `unavailable` or `internal_server_error` (also the app's own SQL aborting, below); the backend instance's own 429 has none. An RLS `USING` that hides rows is no error (fewer rows) |
| `auth_method` | `apikey` (the publishable key), `bearer` (a user's JWT), `sigv4` or `signin_token` (an AWS caller), `anonymous` (no credential; a call with no publishable key reads `apikey`, a 401 `invalid_token`, or `bearer` with a JWT alone) |
| `auth_api_key_id` | The id `backend publishable-key list` shows for a revoked key a refused call sent; absent for a missing, malformed or other branch's key |
| `auth_role` | `anon` with the publishable key alone, `authenticated` with a user's JWT, `service_role` for a SigV4 caller |
| `auth_result` | `success` when the credential was accepted, a `/rest` 4xx included; `failure` on every 401 (an `anon` `42501` included), every 429 and a 4xx of an `auth_event` call; `unknown` on a 5xx the backend answered (one the platform answered has none) |
| `auth_event` | The `/auth` call: `sign_up`, `sign_in`, `sign_out`, `token_refresh`, `password_reset`, `magic_link` or `oauth_callback` |
| `auth_user_id` | The calling user; a sign-in or sign-up that made a session names its user |
| `auth_email_outcome` | What became of the auth email an `/auth` call started: `email_sent`; `email_refused_reserved_domain` (a domain reserved for documentation and testing, such as `example.com` or `.test`, which the shared sender refuses); `email_refused_invalid`, `email_refused_provider` or `email_refused_unavailable`; `email_rate_limited`; `email_skipped_cooldown` (that address got the same kind of email in the last minute; none sent); `email_outcome_unknown`. The call answers 2xx whether or not the email went out (a magic-link request answers 500 when it is not sent), and every 2xx line has the field: it is where a refused send shows. The line carries no address: name the refused domain in your answer as reserved for documentation and testing, and find its users with `aws amplifygen3 backend user list --env <env> --email <domain>` |
| `rows_returned` | Rows a read returned (`0` on an empty result) |
| `time_taken_ms` | The call's duration, milliseconds |
| also | `event_timestamp`, `host` (the backend's own host), `protocol`, `client_ip` and `user_agent` (`node` from server code), `referer`, `content_type`, `request_bytes`, `response_bytes`, `auth_aws_principal` (a SigV4 caller's AWS principal) |

```bash
# Failed sign-ins
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.auth_event = "sign_in" && $.auth_result = "failure" }'
```

A `/rest` write refused by a unique, foreign-key or exclusion constraint or by an RLS `with check` is a `409` `WRITE_CONFLICT` for any caller but `service_role`: read the `database` ERROR line for the real SQLSTATE (`23505`, `23503`, `23P01`, `42501`) and the constraint name (for an RLS refusal the table, and the policy only when a restrictive one refused the row). A `42501` `permission denied for ...` is a missing grant and keeps its code: `401` to `anon` (the publishable key alone, an `rpc` call included) and `403` to a signed-in user.

A `/rest` or `/rest/rpc` call the app's own SQL aborted reads `internal_server_error`: a statement over its `statement_timeout` is a `500` with body `code` `57014`, and a deadlock a `503` with `code` `40P01` and a `Retry-After` (nothing was committed, so retry the transaction). Read the `database` lines for that minute before treating a 5xx as an outage.
