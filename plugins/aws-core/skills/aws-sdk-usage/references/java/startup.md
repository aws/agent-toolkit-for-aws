# Java: First-Request Latency After Startup

## Overview

The first SDK requests in a new JVM are slow because the SDK's request path loads classes and is JIT-compiled on first use. `software.amazon.awssdk.core.warmup.SdkWarmUp` (in `sdk-core`, SDK 2.54.0 and later) runs those request paths during startup without signed AWS API calls. Use it in any service where latency right after a start or deploy matters, not only with CRaC or Lambda SnapStart.

## Call SdkWarmUp once during initialization

```java
import software.amazon.awssdk.core.warmup.SdkWarmUp;

public static void main(String[] args) {
    // Pass the service client interfaces this application builds, for example
    // SqsAsyncClient.class or S3Client.class. Each must be on the classpath.
    SdkWarmUp.warmUp(SqsAsyncClient.class);

    // Then build the clients and start serving traffic.
}
```

- `SdkWarmUp.warmUp(Class...)` warms the named service clients: the sync request path for a sync client class, the async path for an async client class. Pass the client types the application builds.
- `SdkWarmUp.warmUp()` warms every service client on the classpath. Use it when you cannot list the clients; it does more work when many service modules are on the classpath.
- Call it in initialization code that finishes before the application takes traffic: in `main` before the server starts listening or reports ready, or in the constructor or static initializer of the component that owns the SDK clients.
- Use it instead of sending real requests to prime clients. Real priming requests need IAM permissions, act on real resources, and add load on every start.
- If the project's SDK is older than 2.54.0, upgrade it through the BOM (see [`references/java/dependencies.md`](dependencies.md)) before adding the call.

## What it does

- **No signed AWS calls, no credentials, no IAM permissions.** For each service, it builds a throwaway client with an in-memory HTTP client that returns a canned response, anonymous credentials, and a `localhost` endpoint, then sends requests through it.
- **Best-effort HTTP requests.** To warm the HTTP, DNS, and TLS code, it sends an unauthenticated `GET` through each HTTP client implementation on the classpath (sync and async for `warmUp()`; only the kinds matching the passed client classes for `warmUp(Class...)`) to the regional STS endpoint, using the region from `AWS_REGION` or the `aws.region` system property (us-east-1 if unset). A failure is ignored.
- **Safe to call more than once.** `warmUp()` runs at most once per JVM; `warmUp(Class...)` skips clients it already warmed. Both are thread safe. A failure in one service's warm-up does not stop the others, and a failed or unmatched client is logged at warn level and retried on a later call.
- **It warms SDK code, not your client instances.** Your clients still resolve credentials and open connections on their first call.

## CRaC and Lambda SnapStart

Call `SdkWarmUp.warmUp(...)` before the checkpoint so the warmed code is in the snapshot. With Lambda SnapStart, call it in the handler class's static initializer or constructor, which run during the init phase before the snapshot. With CRaC, call it during startup or from a `beforeCheckpoint` hook of an `org.crac.Resource`.

## Lambda cold starts

In a Lambda function, also:

- **Use the AWS CRT-based HTTP client**, not `UrlConnectionHttpClient`: add `software.amazon.awssdk:aws-crt-client` (in the SDK BOM, so no version; it brings `aws-crt` with it) and set `.httpClientBuilder(AwsCrtHttpClient.builder())` on sync clients, or `.httpClientBuilder(AwsCrtAsyncHttpClient.builder())` on async clients, so the service client owns and closes the HTTP client.
- **Exclude the default HTTP clients** from every SDK service dependency, so the JVM does not load them. Service modules bring `apache5-client` (SDK 2.46.0 and later; `apache-client` before) and `netty-nio-client`. Exclude all three:

  ```xml
  <exclusions>
    <exclusion><groupId>software.amazon.awssdk</groupId><artifactId>apache5-client</artifactId></exclusion>
    <exclusion><groupId>software.amazon.awssdk</groupId><artifactId>apache-client</artifactId></exclusion>
    <exclusion><groupId>software.amazon.awssdk</groupId><artifactId>netty-nio-client</artifactId></exclusion>
  </exclusions>
  ```

  In Gradle, use `exclude(group = "software.amazon.awssdk", module = "apache5-client")` and the same for the other two. Confirm with `mvn dependency:tree -Dincludes=software.amazon.awssdk` that none of the three remain.
- **Set the region explicitly** to skip the region lookup: `.region(Region.of(System.getenv(SdkSystemSetting.AWS_REGION.environmentVariable())))`. Lambda sets `AWS_REGION`.
- **Build clients outside the handler method**, in a static field or the handler class's constructor, so warm invocations reuse the client and its connections.

## Common errors

| Error | Cause | Fix |
|---|---|---|
| `package software.amazon.awssdk.core.warmup does not exist` or `cannot find symbol: SdkWarmUp` | SDK older than 2.54.0 | Raise the SDK version through the BOM |
| A warn log says a client class was not warmed | The class is not a service client, or its service module is older than 2.54.0 while `sdk-core` is newer | Pass the generated `*Client` or `*AsyncClient` interface, and align SDK versions with the BOM |
