# Sign-up and Sign-in

`backend.auth.signUp.email`, `signIn.email`, `getSession` and `signOut`; after sign-in the client sends the user's JWT, in cookie or token mode. `createServerAuth` needs `publishableKey`, and sees a token-mode sign-in only when the browser client sets `sessionStore: 'cookie'`.

`backend.auth` is an email-and-password client with namespaced methods:

```ts
const { data, error } = await backend.auth.signUp.email({ email, password, name, callbackURL })   // data: { user, session }, both null if verification is required; callbackURL: the trusted page its link opens
await backend.auth.signIn.email({ email, password })   // data.session.access_token is the JWT (15 minutes)
const { data: { session } } = await backend.auth.getSession()   // session?.user: id and created_at are always set; email, name and emailVerified are optional (check them before use); null signed out
await backend.auth.signOut()
await backend.auth.updateUser({ name: 'New name' })
await backend.auth.changePassword({ currentPassword, newPassword })
await backend.auth.requestPasswordReset({ email, redirectTo })   // link: redirectTo?token=
await backend.auth.resetPassword({ token, newPassword })
await backend.auth.resendVerificationEmail({ email, callbackURL })
```

- After `signIn`, every `backend.from(...)` call carries the user's JWT as `Authorization: Bearer`, so RLS policies `TO authenticated` with `(select auth.uid())` apply to that user. The client renews an expired JWT before the next query. If the backend refuses the session's JWT (the session ended elsewhere), the client re-reads the session once: if the same user is still signed in, it re-sends the request; if not, it signs that tab out (`SIGNED_OUT`) and later calls go out as `anon`.
- In a browser the client picks how the session travels from where the backend is. A backend on the page's own host, any port (as the local stack on another `localhost` port), gets cookie mode: the backend's httpOnly cookie, which the browser keeps as first-party. A backend on another host, as a deployed app's always is, gets token mode: the client keeps the session in `localStorage` (or `sessionStore: 'sessionStorage' | 'memory' | 'cookie'`) and sends it in a request header with no browser cookies, so it works across sites. A redirect sign-in (OAuth, a magic link, an emailed verification link, the Managed Sign-in Page) returns to its callback origin's root with a single-use code valid for 2 minutes: the client created there exchanges it, then opens the page the callback named, so in token mode the app's root page must create the client, or the user stays signed out. `auth: { authMode: 'token' | 'cookie' }` pins a mode. Both modes work against the local stack; `token_mode_unsupported` there means it runs an image older than token mode ([backend-troubleshooting-auth.md](backend-troubleshooting-auth.md)). In Node the default is cookie mode and each client keeps its own session, so separate clients are separate users.
- Error codes are on `error.code`: `PASSWORD_TOO_SHORT` (400), `INVALID_EMAIL_OR_PASSWORD` (401), `USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL` (422).
- An auth call to an unreachable backend does not throw: it resolves to `{ error }` with `error.status` 0 (`AuthRetryableFetchError`, the fetch's own message, such as "Failed to fetch"). Show a "can't reach the server" message.
- When the backend's database refuses an auth call while it restarts (503 `DATABASE_UNAVAILABLE` or `DATABASE_CONNECTION_LIMIT`, with `Retry-After`), the SDK retries it for up to 30 seconds, so a sign-in on a new backend rides out the restart; a longer outage comes back as that 503 in `error`.
- **Language of auth emails and error messages:** `createClient(url, key, { auth: { locale: 'es' } })` sends it as `X-AmplifyGen3-Locale` on every auth call; a call that sets that header itself keeps its own. A value that is not a language tag throws at client creation. `auth.getMethods()` lists the accepted languages in `locales`. What the backend does with it: [backend-auth-signup-email.md](backend-auth-signup-email.md).
- To use a JWT your app already holds instead: `createClient(url, key, { webTokenProvider: () => jwt })`.
- Through the SDK, a publishable key sent as the bearer token (from `webTokenProvider` or in a caller's `Authorization` header), or a non-JWT from `webTokenProvider`, is never sent: the call returns 401 `invalid_credential`, "The bearer token was not sent: ...", naming why.

## Server-side session (createServerAuth)

`createServerAuth({ baseUrl, publishableKey, cookies })` gives server code (route handlers, loaders, middleware) the signed-in user of the incoming request: `getSession()` and `getUser()`, read from its session cookie. `getSessionCookie(request, { baseUrl })` only returns that cookie's value, unvalidated, for a cheap "is there a session?" check.

It reads the request's cookies. In cookie mode that is the backend's own session cookie. In token mode (the default for a backend on another host, as a deployed app's is), the session stays in the browser and the server sees no sign-in, unless the browser client is created with `{ auth: { sessionStore: 'cookie' } }`. Then the client keeps the session in a cookie on the app's own host, `__Host-<storageKey>.session` (not HTTP-only, like the `localStorage` copy), and `createServerAuth` and `getSessionCookie` find it and send it to the backend in the session header:

- Create both with the same backend URL, or pass the same `storageKey` to both: the cookie's name comes from it. `getSessionCookie` without `baseUrl` or `storageKey` doesn't find it.
- A read can extend or end the session. Pass `setCookies` and write each cookie it receives onto your response (Next.js middleware: `response.cookies.set(name, value, options)`). A React Server Component can't set cookies, so write them from middleware.
- `sessionStore` is ignored in cookie mode, so the same client code works against the local stack.

`publishableKey` is required: the SDK sends it as `apikey` on every `/auth` call; without it `createServerAuth` throws `createServerAuth requires the branch's publishableKey.`

```ts
import { cookies } from 'next/headers'
import { createServerAuth } from '@aws-amplifygen3/auth-js/server'

const auth = createServerAuth({
  baseUrl: `${process.env.AMPLIFY_BACKEND_URL}/auth`,
  publishableKey: process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY!,
  cookies: await cookies(),
})
const { data } = await auth.getSession()

// Browser code, for a backend on another host: keep the session where the server can read it.
const backend = createClient(process.env.AMPLIFY_BACKEND_URL!, process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY!, { auth: { sessionStore: 'cookie' } })
```

## Not available

These don't work against an Amplify Gen 3 backend; don't write code that calls them:

- Supabase-style `auth.signInWithPassword`, `auth.getUser` and `auth.onAuthStateChange` on `backend.auth` (use `auth.signIn.email`, `auth.getSession`; server code has `createServerAuth(...).getUser()`).
- Magic links, email OTP, two-factor and passkeys without their `plugins` entry in `amplify.jsonc` `backend.auth` (`magicLink`, `emailOtp`, `twoFactor`, `passkey`; each with `"enabled": true`): the SDK has the calls (`signIn.magicLink`, `signIn.emailOtp`, `signIn.passkey`), but they return an error until the plugin is configured. Configured, magic link and email OTP send email as the verification email does: to Mailpit on the local stack, from the deployed backend's sender.
- A Supabase drop-in: `@aws-amplifygen3/auth-js` has no Supabase-compatible auth client and no `/compat` entry point. Write the code against `backend.auth`.
