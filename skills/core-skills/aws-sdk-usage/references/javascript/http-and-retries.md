# JavaScript v3: HTTP Request Handler, Timeouts, and Retries

## Contents

- [Node.js request handler](#nodejs-request-handler)
- [Request timeout only warns by default](#request-timeout-only-warns-by-default)
- [Browser request handlers](#browser-request-handlers)
- [Retry strategy](#retry-strategy)
- [Cross-region connection timeouts (Node.js 20 and later)](#cross-region-connection-timeouts-nodejs-20-and-later)

## Node.js request handler

Shorthand (v3.521.0 and later): pass the handler options as a plain object.

```js
const client = new S3Client({
  requestHandler: {
    requestTimeout: 15_000,      // ms for the whole request; see the next section
    throwOnRequestTimeout: true, // without this, exceeding requestTimeout only logs a warning
    connectionTimeout: 6_000,    // ms to establish the connection
    httpsAgent: { keepAlive: true, maxSockets: 50 },
  },
});
```

Explicit handler:

```js
import { NodeHttpHandler } from "@smithy/node-http-handler";
import https from "node:https";

const client = new S3Client({
  requestHandler: new NodeHttpHandler({
    httpsAgent: new https.Agent({ keepAlive: true, maxSockets: 200 }),
    requestTimeout: 15_000,
    throwOnRequestTimeout: true,
    connectionTimeout: 6_000,
  }),
});
```

The examples below import the same classes from `@aws-sdk/config` (`@aws-sdk/config/requestHandler`, `@aws-sdk/config/retryStrategy`), a separate package that re-exports the request handlers and retry strategies. It is not installed with the client packages: add it to your dependencies (`npm install @aws-sdk/config`) or import from the `@smithy/*` package instead. `Cannot find module '@aws-sdk/config/...'` means the package is not installed.

Default `maxSockets` is 50 per client. When all sockets are in use, the handler logs:

```text
@smithy/node-http-handler:WARN - socket usage at capacity=N and M additional requests are enqueued.
```

## Request timeout only warns by default

Since `@smithy/node-http-handler` 4.4.0 (October 2025), `requestTimeout` measures the total time of the request, but when it is exceeded the handler only logs a warning and the request keeps running. To fail the request with a `TimeoutError` when the limit is hit, also set `throwOnRequestTimeout: true` in the same handler options, as in the examples above. Do not treat `requestTimeout` alone as an enforced limit.

## Browser request handlers

```js
import { FetchHttpHandler } from "@aws-sdk/config/requestHandler";
const client = new S3Client({ requestHandler: new FetchHttpHandler({ requestTimeout: 30_000 }) });
```

XHR handler, for upload progress events:

```js
import { XhrHttpHandler } from "@aws-sdk/xhr-http-handler";
const handler = new XhrHttpHandler({ requestTimeout: 30_000 });
handler.on(XhrHttpHandler.EVENTS.UPLOAD_PROGRESS, (event) => { /* ... */ });
const client = new S3Client({ requestHandler: handler });
```

## Retry strategy

```js
// Simple: set max attempts
new S3Client({ maxAttempts: 5 });

// Custom backoff
import { ConfiguredRetryStrategy } from "@aws-sdk/config/retryStrategy";
new S3Client({
  retryStrategy: new ConfiguredRetryStrategy(5, (attempt) => 500 + attempt * 1_000),
});

// Adaptive (client-side rate limiting)
new S3Client({ retryMode: "adaptive" });
```

- `retryMode` values are lowercase. The SDK compares the exact string `"adaptive"`, so `retryMode: "ADAPTIVE"` silently runs the standard strategy.
- When `retryStrategy` is set, `retryMode` and `maxAttempts` are ignored.

## Cross-region connection timeouts (Node.js 20 and later)

For cross-region requests that fail with `ETIMEDOUT` or `AggregateError`:

```js
import net from "node:net";
net.setDefaultAutoSelectFamilyAttemptTimeout(500); // default is 250 ms
```
