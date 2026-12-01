# Gen 2: Data Client (Web, Mobile)

Web and React Native: `generateClient<Schema>()` once at module scope, `{ data, errors }` from every call, `observeQuery()` for real-time. Flutter, Swift and Android: [Mobile client](#mobile-client). Common mistakes: JSON written as an object; `generateClient` in a component or in Next.js server code; no `unsubscribe()`.

## Web client

`generateClient<Schema>()` MUST be called once at module scope, never inside a component (a client per render breaks subscriptions and caching and leaks memory). Without `<Schema>` the client is untyped.

```typescript
import { generateClient } from 'aws-amplify/data';
import type { Schema } from '../amplify/data/resource';
const client = generateClient<Schema>(); // module scope

try {
  const { data, errors } = await client.models.Todo.create({ content: 'Ship feature', priority: 'high' });
  if (errors) { /* GraphQL field/validation errors */ }
} catch (err) { /* network or unexpected errors */ }
```

- Every call returns `{ data, errors }`; you SHOULD check `errors` and catch network errors. Same shape for `.list()`, `.get({ id })`, `.update({ id, done: true })`, `.delete({ id })`; filter with `.list({ filter: { done: { eq: false } } })`.
- `a.json()` fields: write `JSON.stringify(obj)` (a raw object fails with "Variable 'metadata' has an invalid value": `AWSJSON` expects a string); reads come back as a JSON string too, so `JSON.parse(record.metadata)` before use.
- Arrays are replaced whole (no append/remove): read, modify, `update({ id, tags: [...old, 'new'] })`. Concurrent writers overwrite each other; busy lists belong in a related model.

**Real-time.** `observeQuery()` (live `{ items }` snapshots; handles pagination, filtering, de-duplication) is the default; `onCreate()` / `onUpdate()` / `onDelete()` give per-event control (animations, toasts). The `useEffect` MUST return `() => sub.unsubscribe()` (else subscriptions pile up: leaks, duplicate updates). `observeQuery` cannot sort server-side: sort on the client. Subscriptions work with every AppSync auth mode, API key included.

```tsx
useEffect(() => {
  const sub = client.models.Todo.observeQuery({ filter: { done: { eq: false } } }).subscribe({
    next: ({ items }) => setTodos(items),
  });
  return () => sub.unsubscribe();
}, []);
// per event: client.models.Todo.onCreate().subscribe({ next: (todo) => ... })
```

React Native uses the same client. Next.js server code uses `generateServerClientUsingCookies` ([Next.js server side](gen2-auth-web.md#nextjs-server-side)).

## Mobile client

- Model operations go through GraphQL (`Amplify.API.query` / `mutate`), not REST (REST calls for model CRUD return errors). Flutter, Swift and Android MUST generate model classes with `npx ampx generate graphql-client-code --format modelgen --model-target <dart|swift|java> --out <dir>` (Flutter `lib/models`, Swift `<app>/AmplifyModels`, Android `app/src/main/java`); without `--format modelgen` it writes TypeScript GraphQL statements, not models. Register them with the API plugin: Flutter `AmplifyAPI(options: APIPluginOptions(modelProvider: ModelProvider.instance))`, Swift `AWSAPIPlugin(modelRegistration: AmplifyModels())`.
- Every platform MUST cancel subscriptions (Flutter `sub.cancel()`, Swift `task.cancel()`, Kotlin `job.cancel()`, callbacks `subscription.cancel()`), or connections leak and data goes stale.
- DataStore (offline sync) is a separate API: MUST NOT mix `DataStore.query()` with `Amplify.API.query()` for one model.

**Flutter:** `Amplify.API.query(request: ModelQueries.list(Todo.classType))` (items in `.response.data?.items`; `.get()` likewise); `Amplify.API.mutate(request: ModelMutations.create(todo))` (`.update()`, `.delete()`; updates via `todo.copyWith(done: true)`); `Amplify.API.subscribe(ModelSubscriptions.onCreate(Todo.classType))` returns a stream: `.listen()`, then `sub.cancel()`.

**Swift** (async/await; shorthand `GraphQLRequest` builders, not Flutter-style classes): `try await Amplify.API.query(request: .list(Todo.self))` (`.success(let todos)`); `try await Amplify.API.mutate(request: .create(newTodo))` (`.update()`, `.delete()`; set fields directly); `Amplify.API.subscribe(request: .subscription(of: Todo.self, type: .onCreate))` with `for try await event in subscription`; `task.cancel()` when the view disappears.

**Android** (coroutines recommended; every call also takes `onSuccess`/`onError` lambdas): build with `Todo.builder().name("My todo").build()`, update with `todo.copyOfBuilder().done(true).build()`.

```kotlin
val res = Amplify.API.query(ModelQuery.get(Todo::class.java, id))   // ModelQuery.list(...); catch ApiException
Amplify.API.mutate(ModelMutation.create(todo))                      // update, delete
val job = scope.launch {                                            // Kotlin Flow
    Amplify.API.subscribe(ModelSubscription.onCreate(Todo::class.java))
        .catch { Log.e("MyAmplifyApp", "Subscription error", it) }
        .collect { Log.i("MyAmplifyApp", "Created: ${it.data.name}") }
}
job.cancel() // when done
```
