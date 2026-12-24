# JavaScript v3: Paginators, Streaming Responses, Middleware, and Cancellation

## Paginators

Use the `paginate*` functions instead of handling continuation tokens yourself:

```js
import { DynamoDBClient, paginateListTables } from "@aws-sdk/client-dynamodb";

const client = new DynamoDBClient({});

const tableNames = [];
for await (const page of paginateListTables({ client }, {})) {
  // page contains a single paginated output.
  tableNames.push(...page.TableNames);
}
```

## Always read or discard streaming responses

Streaming response bodies (for example the S3 `GetObject` `Body`) hold their socket open until they are consumed. Unread streams leave sockets open, which leads to socket exhaustion and memory leaks. Read, pipe, or discard every one:

```js
const { Body } = await client.send(new GetObjectCommand({ Bucket, Key }));

// OK: read as a string or a Uint8Array
const str = await Body.transformToString();
const bytes = await Body.transformToByteArray();

// OK: pipe (passing Body to PutObjectCommand consumes it)
await client.send(new PutObjectCommand({ Bucket: dest, Key, Body }));

// OK: discard
await (Body.destroy?.() ?? Body.cancel?.());

// WRONG: socket stays open
// (no action on Body)
```

A stream can be read only once.

## Middleware

Add custom logic to every command sent by a client:

```js
client.middlewareStack.add(
  (next, context) => async (args) => {
    // inputFilterSensitiveLog replaces members the service marks as sensitive with ***SensitiveInformation***
    console.log(context.commandName, context.inputFilterSensitiveLog(args.input));
    const result = await next(args);
    return result;
  },
  { name: "MyMiddleware", step: "build", override: true }
);
```

The filter covers only members the service model marks as sensitive (for example a Secrets Manager `SecretString`); other inputs, such as DynamoDB item attributes, are logged as is, so log only what you need.

Steps, in order: `initialize`, `serialize`, `build`, `finalizeRequest`, `deserialize`.

Do not change the middleware stack after requests begin on a client created with `cacheMiddleware: true` (see [`references/javascript/performance.md`](performance.md)).

## Cancelling a request

Use the global `AbortController`. The `@aws-sdk/abort-controller` package is deprecated (it moved to `@smithy/abort-controller`); do not add it.

```js
const { S3Client, CreateBucketCommand } = require("@aws-sdk/client-s3");

const abortController = new AbortController();
const client = new S3Client(clientParams);

const requestPromise = client.send(new CreateBucketCommand(commandParams), {
  abortSignal: abortController.signal,
});

// The request is not sent if abortSignal is already aborted.
// The request is destroyed if abortSignal is aborted before the response is returned.
abortController.abort();

// This rejects with an "AbortError" because abortSignal is aborted.
await requestPromise;
```
