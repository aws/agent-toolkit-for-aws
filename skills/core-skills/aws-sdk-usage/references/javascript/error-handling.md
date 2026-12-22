# JavaScript v3: Error Handling

## Service errors

Non-2xx responses are thrown as JavaScript `Error`s with SDK-specific fields:

```js
try {
  await client.send(new CreateFunctionCommand({ /* ... */ }));
} catch (e) {
  if (e?.$metadata) {
    // e.name                     error code string (for example "ResourceNotFoundException")
    // e.$metadata.httpStatusCode HTTP status
    // e.$response                raw HTTP response object
    // e.$responseBodyText        set when the SDK fails to parse the error body (unexpected format)
    console.error(e.name, e.$metadata.httpStatusCode);
  }
}
```

## Checking specific error types

Check by `name` or with `instanceof`. Both are safe, because the SDK overrides `Symbol.hasInstance`:

```js
import { NoSuchKey } from "@aws-sdk/client-s3";

if (e.name === "NoSuchKey") { /* ... */ }
if (e instanceof NoSuchKey) { /* ... */ }
```

## Unparseable error bodies

If the error body cannot be parsed (for example a proxy returned HTML), the message says:

> "Deserialization error: to see the raw response, inspect the hidden field {error}.$response"

Inspect the body with:

```js
if (e.$responseBodyText) console.debug(e.$responseBodyText);
```

## TypeScript: version mismatch compilation error

If you see:

```console
error TS2345: Argument of type 'X' is not assignable to parameter of type 'Y'
  'A' is assignable to the constraint of type 'B', but 'B' could be instantiated with a different subtype
```

it is caused by mismatched `@smithy/types` or `@aws-sdk/types` versions across clients. Fix it by pinning all `@aws-sdk/client-*` packages to the same version range:

```json
{
  "@aws-sdk/client-s3": "<=3.800.0",
  "@aws-sdk/client-dynamodb": "<=3.800.0"
}
```
