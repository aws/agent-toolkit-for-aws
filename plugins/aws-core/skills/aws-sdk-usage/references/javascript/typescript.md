# JavaScript v3: TypeScript Types

## `undefined` in response types: AssertiveClient and UncheckedClient

SDK output members are typed as optional and unioned with `undefined` (for example `Contents?: _Object[] | undefined` on `ListObjectsV2Output`). Two type helpers from `@smithy/types` change that for a client:

| Helper | Effect on output types |
|---|---|
| `AssertiveClient<T>` | Removes `\| undefined` from member types, but keeps optional (`?`) members optional. `res.Contents.map(...)` still fails to compile with "possibly 'undefined'". |
| `UncheckedClient<T>` | Makes output members recursively required, so `res.Contents.map(...)` compiles. |

```ts
import { S3Client } from "@aws-sdk/client-s3";
import type { AssertiveClient, UncheckedClient } from "@smithy/types";

const assertive = new S3Client({}) as AssertiveClient<S3Client>; // optional members stay optional
const unchecked = new S3Client({}) as UncheckedClient<S3Client>; // output members become required
```

Both are compile-time type casts. They add no runtime checks and skip none: a member the service did not return is still `undefined` at runtime, so keep checking values that can be absent.

## Narrow streaming blob types

The `GetObjectCommand` `Body` is typed as a union, because its runtime type depends on the request handler (Node.js or browser). To narrow it:

```ts
import { S3Client } from "@aws-sdk/client-s3";
import type { NodeJsClient } from "@smithy/types";

const client = new S3Client({}) as NodeJsClient<S3Client>;
// Body is now typed as the Node.js stream (Readable) instead of a union
```

`BrowserClient` narrows it for browsers.

## Minimum TypeScript version

There is no official minimum. Use a recent version. The SDK's own TypeScript version is in the root `package.json` of the aws-sdk-js-v3 repository.
