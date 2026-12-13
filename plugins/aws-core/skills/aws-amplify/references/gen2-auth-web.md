# Gen 2: Auth on the Web (Authenticator, Custom UI, Next.js Server Side)

Use the Authenticator unless a fully custom UI is needed; a custom UI MUST handle every `signInStep`; Next.js server routes need cookie-based server auth. Common mistakes: unhandled `signInStep`/`nextStep`; `updateMFAPreference()` before `'DONE'`; callback URL mismatch; multi-page OAuth without `Hub.listen`; missing UI CSS.

## Web Authenticator and flows

The Authenticator is the recommended login UI on every platform: it handles sign-in, sign-up, MFA, social, passwordless, password reset and every intermediate state with no `signInStep` code. Use it unless a fully custom UI is needed.

| Framework | Package | Tag | CSS (MUST import) |
|---|---|---|---|
| React / Next.js | `@aws-amplify/ui-react` | `<Authenticator>` | `@aws-amplify/ui-react/styles.css` |
| Vue | `@aws-amplify/ui-vue` | `<authenticator>` (imported as `Authenticator` in `<script setup>`) | `@aws-amplify/ui-vue/styles.css` |
| Angular | `@aws-amplify/ui-angular` | `<amplify-authenticator>` + `AmplifyAuthenticatorModule` | `@aws-amplify/ui-angular/theme.css` |
| React Native | `@aws-amplify/ui-react-native` | `<Authenticator>` (React props) | none |

```tsx
import { Authenticator } from '@aws-amplify/ui-react';
import '@aws-amplify/ui-react/styles.css';

<Authenticator loginMechanisms={['email']} socialProviders={['google']}>
  {({ signOut, user }) => <main>{user?.signInDetails?.loginId}<button onClick={signOut}>Sign out</button></main>}
</Authenticator>
```

Angular cannot resolve npm CSS via `@import`; list it in `angular.json`: `"styles": ["node_modules/@aws-amplify/ui-angular/theme.css", "src/styles.css"]`.

**Custom UI:** `signIn`, `signUp`, `confirmSignUp`, `confirmSignIn`, `signOut`, `resetPassword` from `aws-amplify/auth`. After `signIn()` you MUST switch on `result.nextStep.signInStep` and handle every value; a missing one stalls the flow with no error.

| `signInStep` | Action |
|---|---|
| `DONE` | Signed in |
| `CONFIRM_SIGN_UP` | `confirmSignUp()` |
| `CONFIRM_SIGN_IN_WITH_TOTP_CODE` / `_SMS_CODE` / `_EMAIL_CODE` | Prompt for the code, `confirmSignIn({ challengeResponse })` |
| `CONTINUE_SIGN_IN_WITH_TOTP_SETUP` | Show the QR URI (`nextStep.totpSetupDetails.getSetupUri('AppName')`), then `confirmSignIn({ challengeResponse: code })` |
| `CONTINUE_SIGN_IN_WITH_MFA_SELECTION` | `confirmSignIn({ challengeResponse: 'TOTP' \| 'SMS' \| 'EMAIL' })` |
| `CONTINUE_SIGN_IN_WITH_MFA_SETUP_SELECTION` | `confirmSignIn({ challengeResponse: 'TOTP' \| 'EMAIL' })` |
| `CONTINUE_SIGN_IN_WITH_EMAIL_SETUP` | Prompt for an email, `confirmSignIn()` |
| `CONTINUE_SIGN_IN_WITH_FIRST_FACTOR_SELECTION` | `confirmSignIn({ challengeResponse: selectedFactor })` |
| `CONFIRM_SIGN_IN_WITH_PASSWORD` / `_NEW_PASSWORD_REQUIRED` / `_CUSTOM_CHALLENGE` | `confirmSignIn({ challengeResponse: password \| newPassword \| answer })` |
| `RESET_PASSWORD` | `resetPassword()` |

OAuth: `signInWithRedirect({ provider: 'Google' })`; multi-page apps MUST call `Hub.listen('auth', ...)` to catch the redirect on page reload. React Native: same APIs, with the Expo scheme in `callbackUrls`.

Sessions (`aws-amplify/auth`; tokens refresh automatically): `getCurrentUser()` gives `{ userId, username, signInDetails? }`; `fetchAuthSession()` gives `{ tokens?, credentials?, identityId?, userSub? }` (`tokens?.idToken`, `tokens?.accessToken`); `fetchUserAttributes()` gives `{ email, phone_number, ... }`. Devices: `rememberDevice()`, `forgetDevice()`, `fetchDevices()` (an array of devices).

## Next.js server side

Server routes MUST be protected with cookie-based server auth, never client-only checks. `generateClient()` in Server Components fails (no browser session).

```typescript
// utils/amplify-server-utils.ts (server actions, middleware, route handlers)
import { createServerRunner } from '@aws-amplify/adapter-nextjs';
import outputs from '@/amplify_outputs.json';
export const { runWithAmplifyServerContext } = createServerRunner({ config: outputs });

// middleware.ts: protect routes
import { fetchAuthSession } from 'aws-amplify/auth/server';
const response = NextResponse.next();
const signedIn = await runWithAmplifyServerContext({
  nextServerContext: { request, response },
  operation: async (ctx) => (await fetchAuthSession(ctx)).tokens !== undefined,
}); // redirect to the login page when !signedIn

// Data in Server Components, Server Actions, App Router API routes
import { generateServerClientUsingCookies } from '@aws-amplify/adapter-nextjs/data';
import { cookies } from 'next/headers';
import type { Schema } from '@/amplify/data/resource';
export const cookieClient = generateServerClientUsingCookies<Schema>({ config: outputs, cookies });
// cookieClient.models.Todo.list(), as on the browser client
```
