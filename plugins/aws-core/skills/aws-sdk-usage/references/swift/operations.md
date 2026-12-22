# Swift: Calling Operations, Model Types, Pagination, and Waiters

## Contents

- [Async code structure](#async-code-structure)
- [Model types](#model-types)
- [Pagination](#pagination)
- [Waiters](#waiters)

## Async code structure

All SDK operations are async. Use an `@main` entry point:

```swift
@main
struct Main {
    static func main() async throws {
        let client = try await S3Client()
        // ... async operations
    }
}
```

## Model types

Model types (the structs and enums used in requests and responses) are namespaced under `<Service>ClientTypes`:

- `S3ClientTypes.Bucket`, `S3ClientTypes.Object`
- `DynamoDBClientTypes.AttributeValue`
- `CloudWatchClientTypes.MetricDatum`, `CloudWatchClientTypes.Dimension`

## Pagination

Paginated operations have a `<operation>Paginated(input:)` method that returns an async sequence of pages:

```swift
let input = ListObjectsV2Input(bucket: "my-bucket")
for try await page in client.listObjectsV2Paginated(input: input) {
    for object in page.contents ?? [] {
        print(object.key ?? "")
    }
}
```

## Waiters

Import `SmithyWaitersAPI`. `WaiterOptions` requires the `maxWaitTime` parameter:

```swift
import AWSS3
import SmithyWaitersAPI

let client = try await S3Client()
_ = try await client.waitUntilBucketExists(
    options: WaiterOptions(maxWaitTime: 120.0),
    input: HeadBucketInput(bucket: "my-bucket")
)
```
