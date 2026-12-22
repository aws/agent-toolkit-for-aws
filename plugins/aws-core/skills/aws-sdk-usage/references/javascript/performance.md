# JavaScript v3: Parallel Workloads in Node.js

## Socket configuration

Set `maxSockets` to match your parallel batch size:

```js
import { NodeHttpHandler } from "@aws-sdk/config/requestHandler";
import { Agent } from "node:https";

const client = new S3Client({
  cacheMiddleware: true, // cache middleware resolution; only if you do not add custom middleware
  requestHandler: new NodeHttpHandler({
    httpsAgent: new Agent({ keepAlive: true, maxSockets: 50 }),
  }),
});

// Shorthand (v3.521.0 and later):
const client = new S3Client({
  requestHandler: { requestTimeout: 3_000, throwOnRequestTimeout: true, httpsAgent: { maxSockets: 50 } },
});
```

- Too few sockets: requests queue and the workload slows down. Too many: overhead from new sockets and a risk of `EMFILE` (too many open files).
- `cacheMiddleware: true` caches the middleware stack per client and command, which reduces per-request overhead. Do not use it if you modify the middleware stack after requests begin.
- For `requestTimeout` and `throwOnRequestTimeout`, see [`references/javascript/http-and-retries.md`](http-and-retries.md).
- To share credentials and the socket pool across clients for several regions, see [`references/javascript/clients.md`](clients.md) ("Multiple regions").

## Streaming deadlock

With limited sockets, do not `await` all the requests before you start consuming their response streams. Each unread body holds a socket, so the remaining requests wait for a socket forever:

```js
// WRONG: deadlocks with maxSockets: 1
const responses = await Promise.all([
  s3.getObject({ Bucket, Key: "1" }),
  s3.getObject({ Bucket, Key: "2" }),
]);
await Promise.all(responses.map((r) => r.Body.transformToByteArray()));

// OK: chain the stream handling onto each request before awaiting
const responses = [s3.getObject({ Bucket, Key: "1" }), s3.getObject({ Bucket, Key: "2" })];
const objects = responses.map((get) => get.then((r) => r.Body.transformToByteArray()));
await Promise.all(objects);
```

## Batch upload example

```js
const BATCH_SIZE = 100;
const client = new S3Client({ requestHandler: { httpsAgent: { maxSockets: 100 } } });

const promises = [];
while (files.length) {
  promises.push(...files.splice(0, BATCH_SIZE).map((f) =>
    client.send(new PutObjectCommand({ Bucket: "b", Key: f.name, Body: f.contents }))
  ));
  await Promise.all(promises);
  promises.length = 0;
}
```
