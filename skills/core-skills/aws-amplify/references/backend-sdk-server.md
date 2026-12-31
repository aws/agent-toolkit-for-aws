# Signing In from Server Code

A server action or route handler signs a user in by posting to `/auth/sign-in/email` and copying the backend's session cookie onto its own response, and `createServerAuth` reads that cookie on later requests. The cookie's name differs between the local stack and a deployed backend, so take it from the answer.

Reading the signed-in user in server code (`createServerAuth`, token mode, `sessionStore: 'cookie'`, the publishable key) is in [backend-sdk-auth.md](backend-sdk-auth.md#server-side-session-createserverauth); this file covers signing a user in.

## Signing a user in

No SDK call signs a user in from server code and sets the browser's cookie: `createServerAuth` only reads a session, and `auth.signIn.email` in Node signs in only that client, which suits server code acting as the user itself (it sends the backend's origin for you) but gives the browser no cookie. So a server action or route handler that signs users in posts to `/auth/sign-in/email` itself, sets the backend's session cookie on its own response, and reads the user on later requests with `createServerAuth` and the request's `cookies` ([backend-sdk-auth.md](backend-sdk-auth.md#server-side-session-createserverauth)).

- The cookie to set is the backend's `session_token` cookie. It is `amplifygen3.session_token` on the local stack, which is plain HTTP, and `__Host-amplifygen3.session_token` on a deployed backend (`__Secure-amplifygen3.session_token` with `advanced.crossSubDomainCookies` on). Take the name from the answer instead of writing one in, so the same code works locally and deployed. `createServerAuth` reads the cookie under any of these names, from `cookies` or `headers`, so the name the answer gives is the one to set.
- A deployed backend's answer first clears stale variants of the cookie, each with an empty value and `Max-Age=0`. Take the `session_token` cookie that has a value: the first one sets an empty cookie, and the next page reads the user as signed out.
- The value arrives percent-encoded, and a framework's cookie setter encodes it again (Next.js `cookies().set` and `response.cookies.set`, SvelteKit `cookies.set`), so decode it first. `createServerAuth` given `cookies` still reads a twice-encoded value, but given `headers`, or in code that forwards the raw `Cookie` header, the backend gets a value it doesn't know and answers signed out.
- Set it HTTP-only, with `Path=/`, `SameSite=Lax`, `Secure` for a `__Host-` or `__Secure-` name (browsers drop such a cookie without it) and the answer's `Max-Age`.

```ts
// lib/server-sign-in.ts
const backendUrl = process.env.AMPLIFY_BACKEND_URL!

export async function signInOnServer(email: string, password: string) {
  const answer = await fetch(`${backendUrl}/auth/sign-in/email`, {
    method: 'POST',
    headers: {
      apikey: process.env.AMPLIFY_BACKEND_PUBLISHABLE_KEY!,
      'content-type': 'application/json',
      origin: new URL(backendUrl).origin,
    },
    body: JSON.stringify({ email, password }),
    cache: 'no-store',
  })
  if (!answer.ok) return { error: String((await answer.json().catch(() => ({}))).code ?? answer.status) }
  for (const line of answer.headers.getSetCookie()) {
    const [pair, ...attributes] = line.split(';')
    const name = pair.slice(0, pair.indexOf('=')).trim()
    const value = pair.slice(pair.indexOf('=') + 1)
    if (!name.endsWith('amplifygen3.session_token') || !value) continue // a stale variant it clears
    const maxAge = attributes.find((a) => a.trim().toLowerCase().startsWith('max-age='))?.split('=')[1]
    const options = { httpOnly: true, secure: name.startsWith('__'), sameSite: 'lax' as const, path: '/', maxAge: Number(maxAge) || undefined }
    return { cookie: { name, value: decodeURIComponent(value), options } } // Next.js encodes it again
  }
  return { error: 'NO_SESSION_COOKIE' }
}

// app/login/actions.ts, the login form's action
'use server'
import { cookies } from 'next/headers'
import { redirect } from 'next/navigation'
import { signInOnServer } from '../../lib/server-sign-in'

export async function signIn(formData: FormData) {
  const result = await signInOnServer(String(formData.get('email')), String(formData.get('password')))
  if ('error' in result) redirect(`/login?error=${result.error}`)
  const { name, value, options } = result.cookie
  ;(await cookies()).set(name, value, options)
  redirect('/dashboard')
}
```

A route handler sets it the same way, on the response it returns: `response.cookies.set(name, value, options)`. On later requests, `createServerAuth(...).getUser()` resolves to `{ data: { user }, error }`, with `user` null when the request carries no live session, so a page or loader that needs a user redirects to the login page on a null `user`. A wrong password comes back as `error` `INVALID_EMAIL_OR_PASSWORD`, and an untrusted `Origin` as `INVALID_ORIGIN` ([backend-auth-signin.md](backend-auth-signin.md)).

## The next page reads the user as signed out

Sign-in from server code answered 200, but the app set the wrong cookie. Either it took the first `session_token` cookie of a deployed backend's answer, which clears a stale variant and has no value, or it wrote in the local name `amplifygen3.session_token` while a deployed backend sends `__Host-amplifygen3.session_token`, or it set the percent-encoded value through Next.js, which encodes it again. Take the `session_token` cookie that has a value, under the name the answer gives, and decode the value before setting it, as `signInOnServer` above does.
