# Java: SDK Client Configuration

## Overview

Settings to apply when you build or change an AWS SDK for Java 2.x service client. Read this whenever you create a client, or write code that uses one, even when the task does not mention configuration.

## Timeouts

### Set both timeouts on every client

Set `apiCallTimeout` and `apiCallAttemptTimeout` on every client. Calls that stream, long-poll, transfer large objects, or run for minutes on the service side need larger values ([long-running calls](#long-running-calls)). The SDK sets no default for either timeout. HTTP client timeouts (socket, connection, read) vary by HTTP client and service and apply to each attempt separately, so they do not bound the whole call. Without `apiCallTimeout`, a call can wait through every retry, or indefinitely.

| Setting | What it bounds | On expiry |
|---|---|---|
| `apiCallTimeout` | The whole call, including every retry attempt and the backoff between them | Throws `ApiCallTimeoutException`; no more retries |
| `apiCallAttemptTimeout` | One HTTP attempt | Throws `ApiCallAttemptTimeoutException`, which is retryable, so the SDK retries while time remains |

Both classes are in `software.amazon.awssdk.core.exception` and extend `SdkClientException`. For async clients, the returned future completes exceptionally with one of them as the cause.

### Pick values

- `apiCallTimeout`: how long the caller can wait for this call.
- `apiCallAttemptTimeout`: shorter than `apiCallTimeout`, so a retry fits. It also has to cover a cold first call, which opens the connection and does the TLS handshake, so do not set it below about 1 second unless you have measured the latency.
- The right values depend on the workload. Tell the user to confirm them with a test against the real service.

```java
import java.time.Duration;
import software.amazon.awssdk.services.sns.SnsClient;

SnsClient sns = SnsClient.builder()
    .overrideConfiguration(o -> o
        .apiCallTimeout(Duration.ofSeconds(2))          // whole call, all retries included
        .apiCallAttemptTimeout(Duration.ofSeconds(1)))  // each attempt
    .build();
```

Set them where the client is built. If the code receives a client built elsewhere, add them where that client is built.

### Long-running calls

For large transfers, streaming, and long polling (S3 `getObject` or `putObject` of large objects, `S3TransferManager`, event stream operations, SQS `receiveMessage` with `waitTimeSeconds`), use a separate client with larger values, or set them on that request with `.overrideConfiguration(o -> o.apiCallTimeout(...).apiCallAttemptTimeout(...))` (not on requests sent through `SqsAsyncBatchManager`; see [`references/java/sqs-batching.md`](sqs-batching.md#get-the-batch-manager-from-the-async-client)).

Some operations return one response but can run for minutes, for example a Lambda `invoke` that waits for the function to finish (the default `RequestResponse` invocation type, up to 15 minutes). These are examples, not a complete list: if you are not sure how long an operation can take, check the service's documented limits.

### Common errors

| Error or symptom | Cause | Fix |
|---|---|---|
| Calls hang for minutes or indefinitely when the service or network is slow | No `apiCallTimeout` or `apiCallAttemptTimeout` | Set both on the client from the caller's latency budget |
| `ApiCallTimeoutException` on large downloads, uploads, or long polls | A short client-wide `apiCallTimeout` applied to a long-running call | Use a separate client with larger values for those calls, or set larger values on those requests |
| `ApiCallAttemptTimeoutException` on the first call after startup | `apiCallAttemptTimeout` too short for a new connection and TLS handshake | Raise it to at least about 1 second, or measure first |
| `ApiCallTimeoutException` after a single slow attempt, with no retry | `apiCallAttemptTimeout` is unset, or as long as `apiCallTimeout` | Set `apiCallAttemptTimeout` well below `apiCallTimeout` |

## Async completion executor

Leave `SdkAdvancedAsyncClientOption.FUTURE_COMPLETION_EXECUTOR` unset; the SDK uses a per-client pool. An executor that runs work on the calling thread (for example `Runnable::run`) can deadlock the client, especially when the future chain issues another SDK request.
