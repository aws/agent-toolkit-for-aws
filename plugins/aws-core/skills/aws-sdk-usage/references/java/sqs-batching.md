# Java: SQS Request Batching

## Contents

- [Overview](#overview)
- [Get the batch manager from the async client](#get-the-batch-manager-from-the-async-client)
- [Custom settings: use the builder](#custom-settings-use-the-builder)
- [Handle every returned future](#handle-every-returned-future)
- [Close the batch manager before the client](#close-the-batch-manager-before-the-client)
- [Common errors](#common-errors)

## Overview

To cut the number of SQS requests from high-volume `SendMessage`, `DeleteMessage`, or `ChangeMessageVisibility` calls, use `SqsAsyncBatchManager` from the `sqs` module (package `software.amazon.awssdk.services.sqs.batchmanager`; requires SDK 2.28.0 or later). It buffers individual calls and sends them as `SendMessageBatch`, `DeleteMessageBatch`, and `ChangeMessageVisibilityBatch` requests, grouped by queue URL. Use it instead of hand-rolled batching, which has to collect entries, assign batch IDs, map per-entry failures back to callers, flush on a timer, and flush on shutdown.

## Get the batch manager from the async client

```java
import java.util.concurrent.CompletableFuture;
import software.amazon.awssdk.services.sqs.SqsAsyncClient;
import software.amazon.awssdk.services.sqs.batchmanager.SqsAsyncBatchManager;
import software.amazon.awssdk.services.sqs.model.SendMessageResponse;

SqsAsyncClient sqs = SqsAsyncClient.create();
SqsAsyncBatchManager batcher = sqs.batchManager(); // default settings; create once and share

CompletableFuture<SendMessageResponse> sent =
    batcher.sendMessage(r -> r.queueUrl(queueUrl).messageBody(body));
sent.whenComplete((response, error) -> {
    if (error != null) {
        // This message was not sent: log it, retry it, or report it to the caller.
    }
});

// At shutdown: the batch manager first, then the client.
batcher.close();
sqs.close();
```

- `batchManager()` exists only on `SqsAsyncClient`. `SqsClient` has no batch manager; a sync application can add an `SqsAsyncClient` for this.
- `batchManager()` takes no arguments. There is no `batchManager(BatchOverrideConfiguration)` overload; for custom settings, use the builder.
- It runs on the client's internal scheduler, so the client must stay open while the batch manager is in use. Each call returns a new batch manager: create one and share it across the threads that send.
- Set timeouts on the `SqsAsyncClient` the batch manager uses, not on individual requests sent through the batch manager: a request-level `apiCallTimeout` covers only the batch call sent later, not the time the request waits in the buffer.

## Custom settings: use the builder

```java
import java.time.Duration;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;

ScheduledExecutorService scheduler = Executors.newSingleThreadScheduledExecutor(); // you own it
SqsAsyncBatchManager batcher = SqsAsyncBatchManager.builder()
    .client(sqs)                   // required
    .scheduledExecutor(scheduler)  // required: build() throws NullPointerException without it
    .overrideConfiguration(o -> o.maxBatchSize(10)
                                 .sendRequestFrequency(Duration.ofMillis(100)))
    .build();

// At shutdown: the batch manager, then your executor, then the client.
batcher.close();
scheduler.shutdown();
sqs.close();
```

The batch manager closes neither the client nor the executor you pass in. `BatchOverrideConfiguration` is `software.amazon.awssdk.services.sqs.batchmanager.BatchOverrideConfiguration`. Every setting is optional. Two of them shape sending: `maxBatchSize` (default and maximum 10; a larger value fails with `IllegalArgumentException`) and `sendRequestFrequency` (default 200 ms: how long a partial batch waits for more entries, which is the latency the batch manager adds).

If you call `batcher.receiveMessage`, its background receives long-poll for the queue's `ReceiveMessageWaitTimeSeconds`, so set the client's `apiCallTimeout` and `apiCallAttemptTimeout` above that wait (see [`references/java/client-configuration.md`](client-configuration.md#long-running-calls)).

## Handle every returned future

`sendMessage`, `deleteMessage`, and `changeMessageVisibility` return a `CompletableFuture` at once; the request goes out later, in a batch. Nothing is thrown at the call site.

- A rejected entry completes its own future exceptionally with an `SqsException` that carries the entry's error code; other entries in the same batch can still succeed. Attach `whenComplete` or `exceptionally`, or collect the futures and check them. Do not discard them.
- Blocking on each future in the calling thread adds up to `sendRequestFrequency` of latency to every call.

## Close the batch manager before the client

`close()` sends every buffered request, waits up to about 5 seconds for in-flight batches so their futures get the service result, then cancels anything still outstanding. It does not close the `SqsAsyncClient` or a caller-supplied executor. Close it before the client: requests still buffered when the client closes cannot be sent. Calls made after `close()` fail with `IllegalStateException`.

## Common errors

| Error | Cause | Fix |
|---|---|---|
| `method batchManager in interface SqsAsyncClient cannot be applied to given types` | There is no `batchManager(BatchOverrideConfiguration)` overload | Use `SqsAsyncBatchManager.builder()` with `overrideConfiguration(...)` |
| `package software.amazon.awssdk.core.batchmanager does not exist` | Wrong package | Import from `software.amazon.awssdk.services.sqs.batchmanager` |
| `NullPointerException: scheduledExecutor cannot be null` | Builder used without `scheduledExecutor(...)` | Pass an executor you own and shut down, or use `sqs.batchManager()` |
| `cannot find symbol` for `batchManager()` on `SqsClient` | The sync client has no batch manager | Use `SqsAsyncClient` |
| A future fails with `IllegalStateException: The client has been shut down.` | Called after the batch manager was closed | Close the batch manager only at shutdown |
| A future fails with `IllegalStateException: Reached MaxBufferSize of: 500` | Too many unsent requests for one queue, usually because batch sends are failing or slow | Check the batch send errors and slow down the callers |
| Messages missing after shutdown | The process exited without `close()`, or the client was closed first | Call `batcher.close()`, then close the client |
