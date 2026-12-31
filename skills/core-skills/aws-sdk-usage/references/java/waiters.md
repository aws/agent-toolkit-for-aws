# Java: Waiters

## Overview

To wait until a resource or execution reaches a state, use a waiter, not a hand-written `Thread.sleep` polling loop. Use the service's generated waiter when it has one; otherwise build a generic `software.amazon.awssdk.core.waiters.Waiter`.

## Generated waiters

Services whose model defines waiters have a generated `<Service>Waiter` (for example `DynamoDbWaiter`) with `waitUntil<Condition>` methods. Get one with `client.waiter()` or `DynamoDbWaiter.builder().client(client).build()`. Each waiter's default delay and attempt limit come from the service model (DynamoDB `TableExists`: 20 seconds, 25 attempts). Override them per call or on the waiter builder:

```java
WaiterResponse<DescribeTableResponse> r = ddb.waiter().waitUntilTableExists(
    b -> b.tableName(table),
    o -> o.maxAttempts(60).waitTimeout(Duration.ofMinutes(20)));
```

`waitTimeout` only caps the total wait; it does not add attempts. To wait longer than the default, raise `maxAttempts` or the delay.

## Services without a generated waiter

Some services, such as Step Functions, have no generated waiter. Build a `Waiter` with the full acceptor set. The waiter applies the first acceptor that matches each poll:

- a success acceptor for the terminal-success status;
- an error acceptor for the terminal-failure statuses;
- a retry acceptor for every in-progress status. A response that matches no acceptor ends the waiter at once with `SdkClientException` "No acceptor was matched for the response", so without a retry acceptor the waiter stops on the first in-progress poll.

Set the limits explicitly. The generic `Waiter` defaults to only 3 attempts with a fixed 5-second delay, and no `waitTimeout`. For a fixed delay, use `backoffStrategyV2(BackoffStrategy.fixedDelayWithoutJitter(...))` from `software.amazon.awssdk.retries.api`: `BackoffStrategy.fixedDelay(...)` waits a random time up to the delay, and `backoffStrategy(...)` and `FixedDelayBackoffStrategy` are deprecated.

```java
import java.time.Duration;
import java.util.EnumSet;
import software.amazon.awssdk.core.waiters.Waiter;
import software.amazon.awssdk.core.waiters.WaiterAcceptor;
import software.amazon.awssdk.retries.api.BackoffStrategy;
import software.amazon.awssdk.services.sfn.model.DescribeExecutionResponse;
import software.amazon.awssdk.services.sfn.model.ExecutionStatus;

Waiter<DescribeExecutionResponse> waiter = Waiter.builder(DescribeExecutionResponse.class)
    .addAcceptor(WaiterAcceptor.successOnResponseAcceptor(r -> r.status() == ExecutionStatus.SUCCEEDED))
    .addAcceptor(WaiterAcceptor.errorOnResponseAcceptor(
        r -> EnumSet.of(ExecutionStatus.FAILED, ExecutionStatus.TIMED_OUT, ExecutionStatus.ABORTED).contains(r.status()),
        "Execution did not succeed"))
    .addAcceptor(WaiterAcceptor.retryOnResponseAcceptor(
        r -> r.status() == ExecutionStatus.RUNNING || r.status() == ExecutionStatus.PENDING_REDRIVE))
    .overrideConfiguration(o -> o
        .backoffStrategyV2(BackoffStrategy.fixedDelayWithoutJitter(Duration.ofSeconds(10)))
        .maxAttempts(180)                       // upper bound on polls; waitTimeout enforces the 30-minute limit
        .waitTimeout(Duration.ofMinutes(30)))
    .build();

DescribeExecutionResponse done = waiter
    .run(() -> sfn.describeExecution(b -> b.executionArn(executionArn)))
    .matched().response().get();
```

A matched error acceptor, an exhausted `maxAttempts` or `waitTimeout`, and an exception that matches no acceptor each throw `SdkClientException`. The error acceptor's message is fixed, so add one error acceptor per failure status if the caller needs to know which one ended the execution. For async clients, use `AsyncWaiter.builder(...)` with a `scheduledExecutorService(...)` and `runAsync`.
