# Gen 2: Data Schema and Authorization

`a.schema()` and `defineData` in `amplify/data/resource.ts`: models, field types, authorization rules and modes. Common mistakes: mode not matching the rules (guest calls need `identityPool`); `apiKeyAuthorizationMode` dropped while public models remain. Relationships, indexes and enums: `gen2-data-relationships.md`; client calls: `gen2-data-client.md`.

```typescript
// amplify/data/resource.ts
import { type ClientSchema, a, defineData } from '@aws-amplify/backend';

const schema = a.schema({
  Todo: a.model({
    content: a.string().required(),
    priority: a.enum(['low', 'medium', 'high']),
    done: a.boolean().default(false),
    dueDate: a.date(),
    owner: a.string(),
  }).authorization(allow => [allow.owner()]),
});

export type Schema = ClientSchema<typeof schema>; // MUST export, or the client is untyped
export const data = defineData({
  schema,
  authorizationModes: { defaultAuthorizationMode: 'userPool' }, // owner rules need userPool
});

// amplify/backend.ts
defineBackend({ auth, data });
```

- Fields: `a.string()`, `a.integer()`, `a.float()`, `a.boolean()`, `a.date()`, `a.datetime()`, `a.timestamp()`, `a.time()`, `a.email()`, `a.url()`, `a.phone()`, `a.ipAddress()`, `a.json()`, `a.id()`, `a.enum([...])`. Chain `.required()` or `.array()`; `.default(value)` on scalars only.
- Formats: `a.date()` `2024-01-15`; `a.time()` `14:30:00.000Z`; `a.datetime()` `2024-01-15T14:30:00.000Z`; `a.timestamp()` epoch SECONDS, not ms (`Math.floor(Date.now() / 1000)`); `a.phone()` accepts digit groups separated by spaces or hyphens, and reads a number without a country code as North American: store E.164 (`+15551234567`) for other countries.
- `.identifier(['sku'])` replaces the generated `id`: no `id` field, queries use `{ sku: 'ABC123' }`, duplicates raise a DynamoDB conditional-check error.

## Authorization rules

```typescript
a.model({ /* fields */ }).authorization(allow => [
  allow.publicApiKey().to(['read']),  // API key, public
  allow.guest().to(['read']),         // identityPool mode
  allow.owner(),                      // creator: full CRUD
  allow.authenticated().to(['read']), // any signed-in user
  allow.group('Admins'),              // Cognito group
  allow.custom(),                     // Lambda authorizer
  allow.resource(myFunc),             // a defineFunction
])

// Per-field rules override the model's
Post: a.model({
  title: a.string(),
  secret: a.string().authorization(allow => [allow.owner()]),
}).authorization(allow => [allow.authenticated().to(['read'])])
```

- Data rules call `allow.guest()` as a METHOD; storage rules use `allow.guest` as a PROPERTY. Mixing them causes TypeScript errors.
- `allow.guest()` and `allow.publicApiKey()` allow unauthenticated access: only for intentionally public, non-sensitive data; prefer `allow.owner()` or `allow.authenticated()` for sensitive data.
- Guest access is on by default: the identity pool `defineAuth` creates allows unauthenticated identities, with no opt-in. Say so when answering a guest-access question. Turning it off (`allowUnauthenticatedIdentities = false`): [gen2-auth-backend.md](gen2-auth-backend.md).
- Rules combine and the MOST PERMISSIVE wins; there are no deny rules. Order from most restrictive: `[allow.owner(), allow.authenticated().to(['read', 'create'])]`.
- Multi-owner: `allow.ownersDefinedIn('editors')` with an explicit `editors: a.string().array()`. Dynamic groups: `allow.groupsDefinedIn('teamGroups')` adds `teamGroups` as a string array; declare it, if at all, as `a.string().array()` (another type fails with "Implicit field teamGroups conflicts with the explicit field definition."). The typed client takes it: `client.models.Project.update({ id, teamGroups: ['Admins'] })`.
- An owner-only field MUST NOT be `.required()` (others cannot supply it on create).

## Authorization modes

`defaultAuthorizationMode` is the mode a client call uses when it passes no `authMode`, and a call whose mode no rule on the model allows is rejected. Set it to the mode the rules use: `userPool` for `owner()`/`authenticated()`/`group()`; `apiKey` for `publicApiKey()`; `identityPool` for `guest()` (`'iam'` is a deprecated name for it). Pass `{ authMode: '...' }` on calls that need another mode. Owner models therefore take a `userPool` default, not `apiKey`. The new default also applies to the existing calls that pass no `authMode`: after a switch to `userPool`, a call to a model that only `publicApiKey()` allows needs `{ authMode: 'apiKey' }`, or it is rejected. Add it to those calls, or, when the user owns that code, tell them which calls need it.

```typescript
authorizationModes: { defaultAuthorizationMode: 'userPool' }   // signed-in users: the recommended start (the starter ships the apiKey line)
authorizationModes: { defaultAuthorizationMode: 'apiKey', apiKeyAuthorizationMode: { expiresInDays: 30 } } // opt-in, public: the key is in the browser bundle, so any visitor can use it
// also lambdaAuthorizationMode: { function: myAuthFn }; guest access: defaultAuthorizationMode: 'identityPool'
```

`allow.publicApiKey()` rules with a `userPool` default and no `apiKeyAuthorizationMode` fail the deploy: `@auth directive with 'apiKey' provider found, but the project has no API Key authentication provider configured.`
