# Gen 2: Functions (defineFunction) and Resource Access

`defineFunction` with `entry`, `runtime` (a number), `environment`, `secret()` and `schedule`; a function cannot touch auth, data or storage until granted in `backend.ts`. Common mistake: resource not in `defineBackend()`. A function runs only when something calls it. For logic the app calls, wire it to a custom query or mutation (`a.query()`/`a.mutation()` with `.handler(a.handler.function(...))`) or to a REST or HTTP API: both are in [gen2-functions-apis.md](gen2-functions-apis.md). A `schedule`, an auth trigger ([gen2-auth-backend.md](gen2-auth-backend.md)) or a storage trigger ([gen2-storage.md](gen2-storage.md)) also runs it.

```typescript
// amplify/functions/my-func/resource.ts
import { defineFunction, secret } from '@aws-amplify/backend';
export const myFunc = defineFunction({
  name: 'my-func',
  entry: './handler.ts',
  timeoutSeconds: 30, // default 3, max 900
  memoryMB: 512,      // default 512
  runtime: 22,        // Node 18 | 20 | 22 | 24, default 22; MUST be a number, NOT 'nodejs22.x'
  environment: {
    TABLE_NAME: 'my-table',
    API_KEY: secret('MY_API_KEY'),  // sensitive values MUST use secret(), never literals
  },
});

// amplify/functions/my-func/handler.ts
import type { Handler } from 'aws-lambda';
import { env } from '$amplify/env/my-func'; // typed; fallback process.env.TABLE_NAME! if esbuild fails on it
export const handler: Handler = async (event) => {
  return { statusCode: 200, body: JSON.stringify({ table: env.TABLE_NAME }) };
};

// amplify/backend.ts
defineBackend({ auth, data, myFunc });
```

- You SHOULD read variables through `$amplify/env/<function-name>` (compile-time types); `process.env.NAME` also works at runtime.
- Set it with `npx ampx sandbox secret set MY_API_KEY` (sandbox) and in the Amplify console for hosted branches ([Secrets](gen2-sandbox-secrets.md#secrets-and-environment-variables)).
- A function can import code shared with other functions from elsewhere in the project, such as `amplify/shared/utils.ts`, by relative path (`../../shared/utils`): the build bundles every file the handler imports.
- Lambda code needs `@types/node` and `@types/aws-lambda` dev dependencies (at the root, or in a function with its own `package.json`).
- Handler types (`aws-lambda`): `S3Handler` returns `void` (not an HTTP response); `APIGatewayProxyHandler` (REST v1, `event.httpMethod`) and `APIGatewayProxyHandlerV2` (HTTP v2, `event.requestContext.http.method`) return `{ statusCode, headers?, body }`; mixing v1/v2 gives malformed responses; `EventBridgeHandler<'Scheduled Event', void, void>` for schedules.
- Schedules: `schedule: 'every 1h'` (`'every 5m'`, `'every 1h'`, `'every day'`, `'every week'`, `'every month'`, `'every year'`) or a cron expression in the same property, e.g. `'0 */1 * * ? *'`.

## Resource access

A function cannot touch auth, data or storage until granted in `backend.ts`, always through Amplify resource references (never hardcoded names or ARNs):

```typescript
const backend = defineBackend({ auth, data, storage, myFunc });
const fn = backend.myFunc.resources.lambda;
fn.addEnvironment('USER_POOL_ID', backend.auth.resources.userPool.userPoolId);
backend.data.resources.tables['Todo'].grantReadData(fn);   // grantWriteData, grantReadWriteData
fn.addEnvironment('TODO_TABLE', backend.data.resources.tables['Todo'].tableName);
backend.storage.resources.bucket.grantReadWrite(fn);       // whole bucket; a key pattern narrows it: grantReadWrite(fn, 'reports/*')
```

Per-path storage access also goes in `defineStorage`: `'reports/*': [allow.resource(myFunc).to(['read', 'write'])]`. Through the data API instead: `allow.resource(myFunc)` (on a model, or the whole schema: `a.schema({...}).authorization(allow => [allow.resource(myFunc)])`), then the Amplify data client in the Lambda. A function that touches data and sits behind API Gateway, or a resolver that also calls data, SHOULD set `resourceGroupName: 'data'` (joins the data stack; no circular dependency).
