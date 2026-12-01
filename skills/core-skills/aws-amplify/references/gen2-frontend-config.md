# Gen 2: Frontend Configuration (Web, React Native)

`Amplify.configure(outputs)` once, in the framework's entry point; Flutter, Swift and Android are in `gen2-frontend-config-mobile.md`. Common mistakes: configure in the wrong file or without the outputs import; `{ ssr: true }` outside Next.js; Astro `client:load`; a React Native package not installed (AsyncStorage, NetInfo).

Configure once, in the entry point. A wrong file or missing outputs import fails silently (calls return undefined/empty, no error). `amplify_outputs.json` MUST exist before the app compiles (else module-not-found): run `npx ampx sandbox --once` first.

| Framework | Entry point |
|---|---|
| React (Vite) | `src/main.tsx` |
| Vue | `src/main.js` / `main.ts` |
| Angular | `src/main.ts` |
| SvelteKit | `src/hooks.client.ts` (no `@aws-amplify/ui-*` for Svelte: use the core APIs) |
| Next.js App Router | a `'use client'` component rendered in root `app/layout.tsx` |
| Next.js Pages Router | `pages/_app.tsx` |
| Astro, Solid, other unsupported | a client-side component |
| React Native | `App.tsx` (Expo); `index.js` before `AppRegistry.registerComponent` (bare) |

```typescript
import { Amplify } from 'aws-amplify';
import outputs from '../amplify_outputs.json';
Amplify.configure(outputs);
```

**Next.js.** `{ ssr: true }` is Next.js-only; MUST NOT be added for React SPA, Vue, Angular or others. App Router sets it globally in a client component because `layout.tsx` is a server component (without it: "Auth UserPool not configured"):

```tsx
// components/ConfigureAmplifyClientSide.tsx
'use client';
import { Amplify } from 'aws-amplify';
import outputs from '@/amplify_outputs.json';
Amplify.configure(outputs, { ssr: true });
export default function ConfigureAmplifyClientSide() { return null; }

// app/layout.tsx
import ConfigureAmplifyClientSide from '@/components/ConfigureAmplifyClientSide';
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (<html><body><ConfigureAmplifyClientSide />{children}</body></html>);
}
```

`<Authenticator.Provider>` is required in `layout.tsx` for auth context (`useAuthenticator`). Pages Router: `Amplify.configure(outputs, { ssr: true })` once in `pages/_app.tsx`; server code (`pages/api/*.ts`, `getServerSideProps`) does not call `Amplify.configure`, it uses `runWithAmplifyServerContext` with `nextServerContext: { request: req, response: res }`. Server auth and data: [Next.js server side](gen2-auth-web.md#nextjs-server-side).

**Astro and other unsupported frameworks.** Scaffold with `npm create amplify@latest -y`; configure in a client-side component, not at build time. Astro is client-side only for Amplify: write a React component (no Astro syntax, no Amplify imports in the `.astro` page) and mount it with `client:only="react"`; MUST NOT use `client:load` (SSR hydration errors).

```tsx
// src/components/AuthenticatedApp.tsx
import { Amplify } from 'aws-amplify';
import { Authenticator } from '@aws-amplify/ui-react';
import outputs from '../../amplify_outputs.json';
Amplify.configure(outputs);
export default function AuthenticatedApp() {
  return <Authenticator>{({ signOut, user }) => <main>Hello {user?.username}</main>}</Authenticator>;
}
// src/pages/index.astro: import it in the frontmatter (--- ... ---), then
//   <html><body><AuthenticatedApp client:only="react" /></body></html>
```

**React Native** uses the web `aws-amplify` package (amplify-js, not the native SDKs); every web API here applies. No plugins, configure only:

```typescript
import { Amplify } from 'aws-amplify';
import outputs from './amplify_outputs.json';
Amplify.configure(outputs);
```

`aws-amplify` loads its React Native polyfills (`react-native-get-random-values` and the rest) through `@aws-amplify/react-native`, so no polyfill import is needed. Each package in the install line ([scaffolding](gen2-scaffolding.md)) MUST be installed: a missing one fails at run time with an error naming it. `@react-native-async-storage/async-storage` stores the tokens; the data client needs `@react-native-community/netinfo`.
