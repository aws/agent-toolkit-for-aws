# JavaScript v3: Lambda Functions

## Clients outside the handler, API calls inside

Initialize SDK clients outside the handler so they are reused across invocations (container reuse), and make API calls inside the handler. SDK clients have no async setup, so creating them outside the handler is safe:

```js
import { S3Client, GetObjectCommand } from "@aws-sdk/client-s3";

const s3 = new S3Client({}); // OK: outside the handler, reused across invocations
export const handler = async (event) => {
  return s3.send(new GetObjectCommand({ /* ... */ }));
};
```

## One-time async initialization

Do not run async setup outside the handler: network requests may be frozen before the first invocation, and time-sensitive signed requests may expire during provisioned concurrency pre-warming. Use a lazy flag inside the handler instead:

```js
// WRONG: risky, network requests may be frozen pre-flight
const ready = prepare();
export const handler = async (event) => { await ready; /* ... */ };

// OK: lazy init inside the handler
let client = null;
export const handler = async (event) => {
  if (!client) client = await prepare();
  return client.getItem({ /* ... */ });
};
```

## SDK version in Lambda runtimes

The Lambda Node.js runtimes bundle a specific SDK version, not the latest. To control the version, bundle the SDK with your function or use a Lambda layer.

Check the installed version:

```js
const pkg = require("@aws-sdk/client-s3/package.json");
exports.handler = () => JSON.stringify(pkg);
```

## Creating a Lambda layer

`package.json` for the layer content:

```json
{
  "dependencies": {
    "@aws-sdk/client-s3": "<=3.750.0",
    "@aws-sdk/client-dynamodb": "<=3.750.0"
  }
}
```

Run `npm install`, then zip it as:

```text
layer_content.zip
└ nodejs/node_modules/@aws-sdk/...
```

Deploy:

```js
import { Lambda } from "@aws-sdk/client-lambda";
import fs from "node:fs";

const lambda = new Lambda();
await lambda.publishLayerVersion({
  LayerName: "my-sdk-layer",
  Content: { ZipFile: fs.readFileSync("./layer_content.zip") },
  CompatibleRuntimes: ["nodejs20.x", "nodejs22.x"],
  CompatibleArchitectures: ["x86_64", "arm64"],
});
```
