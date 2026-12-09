# Gen 2: Project Layout and Scaffolding

Web greenfield: the framework's own scaffolder, then `npm create amplify@latest -y` and `npx ampx sandbox --once`; an existing project or a mobile app: `npm create amplify@latest -y`. Every resource MUST be passed to `defineBackend()`, and `amplify_outputs.json` is generated, never committed. Common mistakes: no `npm create amplify@latest -y` after a framework scaffold (the most common miss); reused `package.json` name; Android outputs outside `res/raw/`, no `INTERNET`, no desugaring; committed `amplify_outputs.json`.

```text
project-root/
  amplify/backend.ts            # defineBackend({ auth, data, ... })
  amplify/auth/resource.ts      # defineAuth({ ... })
  amplify/data/resource.ts      # defineData({ schema })
  amplify/storage/resource.ts   # defineStorage({ ... })
  amplify/functions/my-func/    # resource.ts (defineFunction) + handler.ts
  src/                          # frontend
  amplify_outputs.json          # generated, gitignored: never edit or commit
  package.json
```

- `amplify/` and `src/` MUST be siblings under the project root (different levels break sandbox detection). Monorepo exception: `amplify/` may sit in a `packages/` subdirectory if `amplify_outputs.json` is reachable from the frontend entry point.
- Every resource MUST be passed to `defineBackend()`; one left out never deploys.
- `amplify_outputs.json` is generated, never committed: `npx ampx sandbox` (local), `npx ampx pipeline-deploy` (CI/CD build), `npx ampx generate outputs --app-id <backend-app-id> --branch <branch>` (other frontends in a monorepo). `.gitignore` MUST list `node_modules/`, `.env*`, `amplify_outputs.json`, `.amplify/`.

**Web greenfield.** Create the app with its framework's own scaffolder, then add the Amplify backend to it:

```bash
npm create vite@latest my-app -- --template react-ts && cd my-app && npm install   # or create-next-app, create-vue, ng new
npm create amplify@latest -y   # scaffolds amplify/ and installs the backend dependencies
npx ampx sandbox --once        # writes amplify_outputs.json; the app cannot compile without it
npm run dev
```

The sandbox stack name derives from `name` in `package.json`, so give each project its own name: same-named projects overwrite each other's sandbox.

**Web brownfield** (keeps app code): you SHOULD run `npm create amplify@latest -y`, which scaffolds `amplify/` and installs backend deps in any existing project, supported framework or not. You MUST pass `-y` (otherwise it prompts and hangs in agent/CI shells). Where it conflicts (monorepos, custom build pipelines), install manually:

```bash
npm install --save-dev @aws-amplify/backend@latest @aws-amplify/backend-cli@latest typescript
  # then amplify/backend.ts:  import { defineBackend } from '@aws-amplify/backend'; defineBackend({});
npm install aws-amplify
npm install @aws-amplify/adapter-nextjs   # Next.js SSR: npm create amplify does NOT install it
```

`aws-cdk-lib` and `constructs` are peer deps (npm 7+ installs them; with `--legacy-peer-deps`, install them yourself).

**React Native:**

```bash
npx --yes create-expo-app@latest my-app && cd my-app                   # Expo
npx --yes @react-native-community/cli init MyApp --pm npm && cd MyApp  # or bare CLI
npm create amplify@latest -y
npm install aws-amplify @aws-amplify/react-native @react-native-async-storage/async-storage @react-native-community/netinfo react-native-get-random-values
npx --yes pod-install                                                  # bare CLI, iOS only
```

**Flutter:** `flutter create --platforms ios,android my_app && cd my_app && npm create amplify@latest -y`; add `amplify_flutter: ^2.0.0` and `amplify_auth_cognito: ^2.0.0` to `pubspec.yaml` (plus `amplify_api`, `amplify_storage_s3`, `amplify_authenticator` per feature); `flutter pub get`.

**Swift (Apple platforms):** MUST NOT create the Xcode project from the CLI; assume one is open. (1) `npm create amplify@latest -y` beside the `.xcodeproj`. (2) Swift Package Manager (SPM), File > Add Package Dependencies: `https://github.com/aws-amplify/amplify-swift`, rule **Up to Next Major Version** (MUST NOT pin a branch such as `main`); libraries `Amplify` plus `AWSCognitoAuthPlugin` / `AWSAPIPlugin` / `AWSS3StoragePlugin`. (3) Drag `amplify_outputs.json` into the project navigator ("Copy items if needed") so it ships in the bundle. Platforms: iOS 15+, macOS 12+, tvOS 15+, watchOS 9+, visionOS 1+.

**Android:** MUST NOT create the project from the CLI; assume an existing Android Studio project. (1) `npm create amplify@latest -y` in the project root. (2) `app/build.gradle.kts` (give these explicit desugaring steps, not just a mention):

```kotlin
android {
    compileOptions { isCoreLibraryDesugaringEnabled = true } // MUST for minSdk < 26
}
dependencies {
    implementation("com.amplifyframework:core:2.+")
    implementation("com.amplifyframework:aws-auth-cognito:2.+") // aws-api, aws-storage-s3 per feature
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:<version>")
}
```

(3) Copy `amplify_outputs.json` into `app/src/main/res/raw/` (MUST; not the project root). `AndroidManifest.xml` MUST declare `<uses-permission android:name="android.permission.INTERNET"/>` (without it every call fails with a network error).

Run the sandbox before opening a mobile project: it cannot build without the outputs.
