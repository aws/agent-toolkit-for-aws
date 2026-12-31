# Amplify Gen 2

This is the Gen 2 guide: on a Gen 2 project use only the Gen 2 commands and APIs in it and in the files it names (`npx ampx`, `aws amplify`, and `define*` resources under `amplify/`). Find the task in the table and read the files it names in one step.

| Task | File |
|---|---|
| Project layout, `defineBackend`; a new web app (the framework's scaffolder, then `npm create amplify`) or an existing one (`npm create amplify`); React Native, Flutter, Swift, Android setup | `gen2-scaffolding.md` |
| `Amplify.configure` and the entry point per web framework; Next.js `{ ssr: true }`, Astro, React Native | `gen2-frontend-config.md` |
| Flutter, Swift, Android plugins and `configure()` | `gen2-frontend-config-mobile.md` |
| `npx ampx sandbox`; secrets (`secret()`, `sandbox secret set`), environment variables | `gen2-sandbox-secrets.md` |
| Amplify Hosting: `create-app`, service role, `amplify.yml`, `pipeline-deploy`, monorepo; branch environments, custom domains, rollback | `gen2-hosting.md` |
| `defineAuth`: email or phone login, MFA, passwordless (OTP, passkeys), Cognito triggers, groups, guest access | `gen2-auth-backend.md` |
| Social and enterprise login: Google, Facebook, Apple, Amazon, OIDC, SAML | `gen2-auth-social.md` |
| Web sign-in: `<Authenticator>`, custom UI (`signInStep`), OAuth redirect, sessions; Next.js server-side auth and data | `gen2-auth-web.md` |
| Flutter, Swift, Android sign-in: Authenticator, custom UI, social login | `gen2-auth-mobile.md` |
| `defineData` schema, field types, authorization rules (`allow.*`) and modes | `gen2-data-schema.md` |
| Relationships (`hasMany`, `belongsTo`), secondary indexes, enums, custom types | `gen2-data-relationships.md` |
| Data client: `generateClient`, CRUD, real-time (`observeQuery`); Flutter, Swift, Android `Amplify.API` | `gen2-data-client.md` |
| `defineStorage`: access rules and paths, `{entity_id}`, multiple buckets, upload triggers | `gen2-storage.md` |
| Storage client: `uploadData`, `getUrl`, `StorageBrowser`, `FileUploader`; Flutter, Swift, Android `Amplify.Storage` | `gen2-storage-client.md` |
| `defineFunction`: environment, secrets, schedules, handler types; granting a function auth, data or storage access | `gen2-functions.md` |
| Custom queries and mutations (`a.query()`, `.handler()`); REST and HTTP APIs (API Gateway) | `gen2-functions-apis.md` |
| AI: `a.conversation()`, `a.generation()`, models, React AI UI | `gen2-ai.md` |
| Custom CDK stacks, `addOutput`, `cfnResources` overrides (password policy, DynamoDB), Geo, PubSub, Face Liveness, circular dependencies | `gen2-cdk-geo-pubsub.md` |

By platform: Flutter, Swift and Android in `gen2-scaffolding.md`, `gen2-frontend-config-mobile.md`, `gen2-auth-mobile.md`, `gen2-data-client.md` and `gen2-storage-client.md`; React Native uses the web files, plus its own notes in `gen2-scaffolding.md` and `gen2-frontend-config.md`.

## Defaults and detection

**Detection.** A project is Gen 2 when any one of `amplify/backend.ts`, `@aws-amplify/backend` in `package.json`, or `amplify_outputs.json` is present. `amplify/.config/` or `aws-exports.js` alone means Gen 1, not covered here. The host skill's detection table decides.

**Prerequisites:** Node.js `^18.19.0 || ^20.6.0 || >=22` and npm; AWS credentials (`aws sts get-caller-identity` succeeds); `npx ampx --version` prints a version; Xcode, Android Studio or the Flutter SDK for mobile.

**Defaults** when the user does not specify:

- Web: React (Vite); you SHOULD say why. Mobile: you MUST ask (Flutter, Swift, Android, React Native); there is no mobile default. "Build an app" with neither: you MUST ask first; the choice affects every later step. Backend-only request: skip frontend integration.
- npm unless yarn/pnpm is named. TypeScript: backends are TypeScript-only; frontends follow the project's language. Next.js: App Router unless Pages Router is named. React Native: ask Expo or bare CLI.
- Auth: you MUST ask which login method (email/password, social, SAML, passwordless, ...) and MUST NOT assume one.
- Data authorization: prefer signed-in access. With auth, private models use `allow.owner()` (or `allow.authenticated()` for data every signed-in user reads) with `defaultAuthorizationMode: 'userPool'`; `allow.publicApiKey()`, the starter's default, is only for data meant to be public, so add auth before the app stores a user's data. To add a model to an existing app, put it beside the existing models in the same `a.schema({...})` and keep `apiKeyAuthorizationMode` while any model uses `allow.publicApiKey()`. Existing public models keep theirs, and their calls that pass no `authMode` then need `{ authMode: 'apiKey' }` ([gen2-data-schema.md](gen2-data-schema.md#authorization-modes)).

## Pitfalls

Pre-flight checklist for every task; each fails silently or late. Each file in the table opens with its own common mistakes.

- Setup: no `--once` in agent/CI (hangs); `npm run dev` before `amplify_outputs.json` exists; no `npm create amplify@latest -y` after a framework scaffold (the most common miss); configure in the wrong file or without the outputs import.
- Backend: resource not in `defineBackend()`.
- Deploy: committed `amplify_outputs.json`; hardcoded or echoed secrets.

## Links

https://docs.amplify.aws/ai/llms.txt (docs for LLMs); https://ui.docs.amplify.aws/ (UI). Gen 2 docs: `https://docs.amplify.aws/<react|nextjs|vue|angular|react-native|flutter|swift|android>/` (`build-a-backend/`, `ai/`, `deploy-and-host/`, `reference/cli-commands/`).
