# Server-side Admin

`createServerAdmin` (`@aws-amplifygen3/auth-js/server`) manages users as `service_role`, signed with AWS SigV4 and no key: server-side only. Deployed code signs as the environment's role (`amplifygen3:Connect`); for the branch's own host the SDK signs for `AWS_REGION`.

`@aws-amplifygen3/auth-js/server` manages users as **`service_role`**, which bypasses RLS: server-side only, never in browser code or a client-exposed variable.

Install it with `npm install @aws-amplifygen3/auth-js`; `@aws-amplifygen3/backend-client-js` brings it too ([Install](backend-sdk-client.md#install)).

```ts
import { createServerAdmin } from '@aws-amplifygen3/auth-js/server'

const admin = createServerAdmin({ baseUrl: `${backendUrl}/auth` })   // no key
await admin.createUser({ email, password, name })
await admin.listUsers({ limit: 50, offset: 0 })          // data: { users, total }
await admin.listUsers({ search: { field: 'email', value: email } })   // case-insensitive "contains"; match u.email exactly
await admin.getUser({ id })
await admin.updateUser({ userId, data: { name } })        // fields go under `data`
await admin.deleteUser({ userId })                        // error.code USER_HAS_DEPENDENT_ROWS (409): rows still reference the user
await admin.setUserPassword({ userId, newPassword })      // operator reset; existing sessions stay signed in
await admin.listUserSessions({ userId })                  // data: { sessions } (each has a `token`)
await admin.listSessions({ limit: 50 })                   // every user's sessions: { sessions, total }
await admin.revokeSession({ token })                      // sign out one session
await admin.revokeUserSessions({ userId })                // sign a user out everywhere
await admin.banUser({ userId, reason })                   // refuse every sign-in (403 BANNED_USER) and sign them out; no expiry
await admin.unbanUser({ userId })
```

- The browser client's `auth.admin.*` methods (`createUser`, `listUsers`, `setRole`, `banUser`, `removeUser`, `impersonateUser`) are stubs that throw `AuthPluginNotEnabledError`, and Supabase-style names such as `updateUserById` are not there at all: admin calls go through `createServerAdmin`.
- Results are `{ data, error }`; a failure, including one resolving AWS credentials, comes back as `error` rather than a throw. `setUserPassword` enforces the same length policy as sign-up (`password must be at least 8 characters`, 400). After resetting a password you believe was stolen, follow with `revokeUserSessions`.
- **Deployed:** the AWS SigV4 signature grants `service_role`: any principal in the backend's owning account with `amplifygen3:Connect`. No key is needed, and there is no secret key. The SDK signs with the ambient AWS credential chain by default; pass `awsCredentialsProvider` to sign as a specific identity instead. The branch's own host (`AMPLIFY_BACKEND_URL`) names no AWS region, so the SDK signs for `AWS_REGION` (else `AWS_DEFAULT_REGION`): deployed server code has it, and a script on your machine must set it to the backend's region, or the call fails with "Cannot determine the SigV4 signing region". Give the SDK that URL as it is (`createServerAdmin` takes it plus `/auth`): it refuses any other path before sending (`unsignable_base_url`, "Invalid baseUrl for a SigV4-signed request").
- **Deployed server code signs as the environment's role.** For an app with a backend, a deployment's session policy in the default `scoped` mode allows `amplifygen3:Connect`, so `createServerAdmin` and `createClient` with `awsCredentialsProvider` get `service_role` from deployed code. If one answers 403 from a deployed route while the same code works from your machine, read the deployment's `SessionPolicy` (`aws amplifygen3 deployment get --id <id> --output json`); if it lacks `amplifygen3:Connect`, switch the environment with `aws amplifygen3 env edit --env <env> --role-permissions-mode full`, then deploy again. `full` lets the app use every permission on its role (roles the CLI creates have `PowerUserAccess`), so get the user's go-ahead first, and narrow the role to what the app needs (`env edit --role-arn`, [integration-custom.md](integration-custom.md#service-known-up-front-role-first-then-the-app)). Don't put AWS access keys in the app's environment variables to get around it.
- **Local:** the same call, with no key and no AWS credentials. The SDK detects the loopback URL and signs with fixed placeholder credentials; the local stack checks only that a request is signed. There is no local secret key: `hsk_v1.local` is refused with a 401, and a `secretKey` option throws.

## Keys and credentials on `createClient`

| What you pass | Local stack | Deployed |
|---|---|---|
| Publishable key | `anon` until sign-in, then the user's JWT | Same |
| `{ awsCredentialsProvider }` with no key (`createClient(url, { awsCredentialsProvider })`), or a publishable key + `awsCredentialsProvider` (the key is sent and ignored) | `service_role`: the SDK signs with placeholder credentials and never calls your provider, so no AWS credentials are needed | `service_role`: the signature from the owning account grants it, bypassing RLS. Cannot be combined with `webTokenProvider` |
| `webTokenProvider` | The JWT you supply | Same |

Server code that must read across users (an admin dashboard, a job) uses a `service_role` client:

```ts
import { createClient } from '@aws-amplifygen3/backend-client-js'
import { fromNodeProviderChain } from '@aws-sdk/credential-providers'   // npm install @aws-sdk/credential-providers

const admin = createClient(process.env.AMPLIFY_BACKEND_URL!, { awsCredentialsProvider: fromNodeProviderChain() })   // no key
const { count } = await admin.from('notes').select('*', { count: 'exact', head: true })   // every row: RLS is bypassed
```

A keyless client's `backend.auth` calls carry no key, so the backend refuses them: use `createServerAdmin` for user admin.

For the branch's own host it signs for `AWS_REGION` ([Server-side admin](#server-side-admin)).
