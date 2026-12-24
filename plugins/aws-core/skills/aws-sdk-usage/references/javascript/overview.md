# JavaScript v3 References

## Overview

Topic index for the AWS SDK for JavaScript v3 (`@aws-sdk/*` packages, Node.js and browsers). Before writing or changing SDK code, read every file whose condition applies. The paths in the second column are relative to the skill root; when the skill was loaded through `retrieve_skill`, pass that path as the `file` parameter.

| Read when | File |
|---|---|
| creating or configuring any client: packages and imports, client styles, Node.js version floors, region, client reuse, reading `client.config`, endpoints, FIPS and dual-stack, protocol selection, logging, or S3 region redirects | [`references/javascript/clients.md`](clients.md) |
| setting the HTTP request handler, `maxSockets`, request or connection timeouts, or retry behavior, or when cross-region connections fail with `ETIMEDOUT` | [`references/javascript/http-and-retries.md`](http-and-retries.md) |
| choosing or configuring credentials: the default chain, assume role, named profiles, web identity, Cognito, custom chains, or the STS region a credential provider uses | [`references/javascript/credentials.md`](credentials.md) |
| paginating, reading or discarding a streaming response body, adding middleware, or cancelling a request | [`references/javascript/requests.md`](requests.md) |
| handling service errors, error responses the SDK cannot parse, or a TypeScript `TS2345` error between SDK packages | [`references/javascript/error-handling.md`](error-handling.md) |
| reading or writing DynamoDB items with `@aws-sdk/lib-dynamodb` (marshalling, large numbers, pagination, teardown) | [`references/javascript/dynamodb.md`](dynamodb.md) |
| presigning S3 URLs or POST forms, uploading with `@aws-sdk/lib-storage`, or using S3 waiters | [`references/javascript/s3.md`](s3.md) |
| running many requests in parallel in Node.js, or when requests hang or queue under load | [`references/javascript/performance.md`](performance.md) |
| writing a Lambda function that uses the SDK, choosing the SDK version in Lambda, or doing one-time async setup | [`references/javascript/lambda.md`](lambda.md) |
| typing SDK responses in TypeScript (`undefined` in output types, streaming `Body` types) | [`references/javascript/typescript.md`](typescript.md) |
| validating input at runtime or serializing SDK shapes to JSON or CBOR with schemas | [`references/javascript/schemas.md`](schemas.md) |
| using S3 Multi-Region Access Points, CloudFront KeyValueStore, or any request that needs SigV4a | [`references/javascript/sigv4a.md`](sigv4a.md) |
