# Swift: Service Clients and Client Configuration

## Contents

- [Overview](#overview)
- [Use the struct config types](#use-the-struct-config-types)
- [Create a client](#create-a-client)
- [Region](#region)
- [Config parameters and their order](#config-parameters-and-their-order)
- [HTTP client settings](#http-client-settings)

## Overview

Every service client follows the same pattern: `<Service>Client`, configured with the struct `<Service>Client.<Service>ClientConfig`. Read this file before creating any client or config.

## Use the struct config types

Never use `S3ClientConfiguration` or `DynamoDBClientConfiguration`: these are deprecated classes. Use the struct config types:

- `S3Client.S3ClientConfig` (not `S3ClientConfiguration`)
- `DynamoDBClient.DynamoDBClientConfig` (not `DynamoDBClientConfiguration`)
- `STSClient.STSClientConfig` (not `STSClientConfiguration`)

The same holds for every other service: `<Service>Client.<Service>ClientConfig`, never `<Service>ClientConfiguration`.

```swift
// Correct: struct config
let config = try await S3Client.S3ClientConfig(region: "us-west-2")
let client = S3Client(config: config)

// Wrong: deprecated class
// let config = try await S3Client.S3ClientConfiguration(region: "us-west-2")
```

## Create a client

```swift
import AWSS3
import AWSDynamoDB

// Simple: resolves the region automatically
let s3 = try await S3Client()
let dynamo = try await DynamoDBClient()

// With a region
let s3West = try S3Client(region: "us-west-2")

// With a config: arguments in declaration order
let config = try await S3Client.S3ClientConfig(
    useFIPS: true,
    awsRetryMode: .adaptive,
    maxAttempts: 5,
    region: "us-west-2"
)
let client = S3Client(config: config)

// With a custom endpoint and credentials
let endpointConfig = try await S3Client.S3ClientConfig(
    awsCredentialIdentityResolver: resolver,
    region: "us-west-2",
    endpoint: "https://s3.custom-endpoint.com"
)
```

For credential resolvers, see the Swift credentials reference.

## Region

`region` is optional. The async initializers (`try await S3Client()` and `try await <Service>Client.<Service>ClientConfig(...)`) resolve it when you leave it out: from `AWS_REGION` or `AWS_DEFAULT_REGION`, then the shared config profile, then instance metadata. The synchronous config initializer (`try <Service>Client.<Service>ClientConfig(...)` without `await`) does not resolve it, so pass `region:` when you use it.

## Config parameters and their order

Swift requires labeled arguments to appear in the order they are declared. The common config parameters, in declaration order:

1. `useFIPS`: enable FIPS endpoints
2. `useDualStack`: enable dual-stack endpoints
3. `awsCredentialIdentityResolver`: custom credentials
4. `awsRetryMode`: retry strategy (`.adaptive`, `.standard`, `.legacy`)
5. `maxAttempts`: maximum attempts per request
6. `region`: AWS Region
7. `endpoint`: custom endpoint URL
8. `httpClientEngine`: custom HTTP client engine
9. `httpClientConfiguration`: an `HttpClientConfiguration` for the HTTP client

Other parameters sit between these, and some services add their own (S3 has several). For service-specific options or the exact order, check `Sources/Services/AWS<Service>/Sources/AWS<Service>/<Service>Client.swift` in the SDK repository (`awslabs/aws-sdk-swift`).

## HTTP client settings

Do not pass `URLSessionHTTPClient` as `httpClientEngine`. It exists only on Apple platforms, where it is already the default engine, so the code gains nothing there and does not compile on Linux. Leave `httpClientEngine` unset, and pass HTTP settings through `httpClientConfiguration:`:

```swift
import AWSS3
import ClientRuntime

let config = try await S3Client.S3ClientConfig(
    region: "us-east-1",
    httpClientConfiguration: HttpClientConfiguration()
)
```
