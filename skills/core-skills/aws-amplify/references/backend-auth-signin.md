# Signing Users In

Sign-in is served under `<endpoint>/auth`: a cookie session, exchanged at `GET /auth/token` for a 15-minute JWT, with no refresh token. Every `/auth` call sends the publishable key as `apikey`, and server code that calls `/auth` an `Origin` the backend trusts; the Managed Sign-in Page is off by default.

When the JWT expires (a `401`), call `GET /auth/token` again with the session cookie and retry once. A session lasts 7 days, and using it extends it at most once a day (`backend.auth.session.expiresIn`, `session.updateAge`, in seconds). A password-reset link and a verification link each work for 1 hour (`emailAndPassword.resetPasswordTokenExpiresIn`, `emailVerification.expiresIn`, 300 to 86400 seconds).

This is the app's own sign-in. Access control's sign-in gate is a separate thing: it has no sign-up, and its identity never reaches `auth.uid()` ([access-control.md](access-control.md#access-control-or-backend-sign-in)).

Every `/auth` call sends the publishable key as `apikey` (`hpk_v1.local` locally), as a Data API call does; without it the answer is `401` `invalid_credential` ([backend-auth-keys.md](backend-auth-keys.md)).

| Request | Purpose |
|---|---|
| `POST /auth/sign-up/email` | Create a user (`{"email", "password", "name"}`; without `name`, 400 `VALIDATION_ERROR`; the SDK fills it from the email if omitted) |
| `POST /auth/sign-in/email` | Sign in; sets the session cookie |
| `GET /auth/token` | Exchange the session cookie for a JWT |
| `GET /auth/get-session` | Current session |
| `POST /auth/sign-out` | End the session (a request carrying the session cookie needs an `Origin` the backend trusts, or it gets 403 `MISSING_OR_NULL_ORIGIN`) |

Locally, verification and reset emails land in Mailpit ([local run](backend-local-dev-server.md)).

- A configured provider's sign-in starts at `POST /auth/sign-in/social` with `{"provider": "google", "callbackURL": ...}` (the SDK's `auth.signIn.social`), which answers with the provider's authorize URL; the provider's redirect URI is `<endpoint>/auth/callback/<provider>`. An unconfigured provider answers `PROVIDER_NOT_FOUND`.
- **Server code that calls `/auth` itself** (sign-up, sign-in with `fetch`) should send an `Origin` the backend trusts: the backend's own origin, one of its environment's own Amplify URLs or custom domains (trusted without an entry), or one listed in `trustedOrigins`. The backend's own origin is that of the deployment's `AMPLIFY_BACKEND_URL` (`backend info` prints it as `BackendUrl`), which each deployment sends to the backend to trust (if it answers 403 `INVALID_ORIGIN`, deploy again). An untrusted `Origin` gets 403 `INVALID_ORIGIN`. Without an `Origin`, a call with no cookie and no browser `Sec-Fetch-Site` header is taken for a server and succeeds, locally and deployed; one that carries a cookie or `Sec-Fetch-Site` gets 403 `MISSING_OR_NULL_ORIGIN`. The SDK's `auth.signIn.email` and `auth.signUp.email` send the backend's origin from Node for you.
- Two-step sign-in and passkeys: [Two-step verification](#two-step-verification).
- An emailed link (verification, magic link, password reset, account deletion) with a callback on the app's site and an expired or unknown token, or a used one for a magic link, password reset or account deletion, ends on the backend's "Sign-in failed" page (`/auth/callback/error?error=INVALID_TOKEN` or `TOKEN_EXPIRED`), not on the site: the app's page gets no `?error=`. A verification link isn't single-use: opened again before it expires, it still goes to the app's callback.

## Managed Sign-in Page

A backend can serve ready-made sign-in, sign-up and password-reset pages under `<endpoint>/auth/ui/`: the fastest way to get sign-in working while you develop. An app can keep them as its sign-in, or build its own screens with the SDK (`auth.signIn`, `auth.signUp`, and `auth.getMethods()` for the methods the backend serves). The pages have one look (no app styling): their tab title and the sign-in and sign-up headings show the app's display name ([backend-auth-signup-email.md](backend-auth-signup-email.md)), and they are in English, Spanish or Simplified Chinese (the link's `lang`, else the browser's languages, else English).

- They are off by default (every page answers 404). Turn them on in `amplify.jsonc` `backend.auth`, which both `aws amplifygen3 local run` and `deploy` read: `"backend": { "auth": { "appName": "Acme Notes", "emailAndPassword": { "enabled": true }, "platform": { "hostedUi": { "enabled": true } } } }`. Keep `emailAndPassword` in it: an `auth` block replaces the default settings, and without it the pages offer no way to sign in.
- Send the browser there with the SDK; the user comes back signed in:

  ```ts
  location.assign(backend.auth.hostedSignInUrl({ redirectUri: 'https://studio.example.net/' }))
  // back at redirectUri: backend.auth.getSession()
  ```

  `page: 'sign-up'` opens the sign-up page, and `lang: 'es'` (`en`, `es` or `zh`; any other throws) picks the pages' language. The URL carries the publishable key, so the client must be created with it.
- In token mode (the default for a backend on another host than the page, [backend-sdk-auth.md](backend-sdk-auth.md)) the sign-in comes back to the root of `redirectUri`'s origin first: the client created there exchanges the code, then opens `redirectUri` (with `sessionStore: 'memory'` it shows `redirectUri` in the address bar instead of loading it, since a load would empty the in-memory session). So the app's root page must create the client, or the user stays signed out. An older `@aws-amplifygen3/auth-js` stays on the root and loses `redirectUri`: update it and `@aws-amplifygen3/backend-client-js`.
- `redirectUri` must be an absolute URL on `trustedOrigins`, or, on a deployed backend, on the environment's `Visit:` URL, one of its custom domains or a recent preview URL; the page refuses any other with a 400. **An older preview URL, or a page Amplify doesn't host, needs its exact origin in `trustedOrigins`**: it is not among the hosts a deployment sends, and in token mode the page hands the session back only to an exact entry, not a wildcard match.
- The pages show the sign-in methods the auth settings turn on, and `auth.getMethods()` reports whether they are served (`hostedUi`).

## Two-step verification

For a user with two-step verification on, an emailed sign-in code or magic link stands in for the password, and the sign-in goes on to the second step:

- `signIn.emailOtp` resolves with `session: null`, `twoFactorRedirect: true` and `twoFactorMethods`.
- A magic link returns to its `errorCallbackURL`, else its `callbackURL`, with `error=TWO_FACTOR_REQUIRED` and `two_factor_methods`; `auth.getRedirectResult()` on that page reports the step. In token mode it reports a 403 `TWO_FACTOR_REQUIRED` error instead: offer the password or an emailed code.
- Finish with `twoFactor.verifyTotp` or `twoFactor.verifyBackupCode`. The emailed second factor is refused after an emailed sign-in: `/two-factor/send-otp` and `/two-factor/verify-otp` answer 403 `EMAILED_SECOND_FACTOR_REFUSED`.
- A user whose only second factor is the emailed code gets 403 `TWO_FACTOR_REQUIRES_PASSWORD` (a link opens the error page with it): that user signs in with the password, then the emailed code. A magic link sent without a `callbackURL` on a trusted origin gets the same refusal, so pass `callbackURL` to `signIn.magicLink`.

A browser that an earlier second step trusted (`trustDevice`) skips the step, as after a password. The Managed Sign-in Page takes the step itself. Every passkey must verify its user with the device's PIN, fingerprint or face: a passkey response without it gets 401 `PASSKEY_USER_VERIFICATION_REQUIRED`. Show the error's message and offer password sign-in rather than retrying.
