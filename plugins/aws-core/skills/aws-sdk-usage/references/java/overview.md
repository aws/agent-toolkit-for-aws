# Java 2.x References

## Overview

Topic index for the AWS SDK for Java 2.x. Before writing or changing SDK code, read every file whose condition applies. The paths in the second column are relative to the skill root; when the skill was loaded through `retrieve_skill`, pass that path as the `file` parameter.

| Read when | File |
|---|---|
| building, configuring, or receiving a service client, or writing code that calls an AWS API, even when the task does not mention timeouts or configuration | [`references/java/client-configuration.md`](client-configuration.md) |
| adding, removing, or upgrading any `software.amazon.awssdk` dependency, or when an SDK class fails with `NoSuchMethodError`, `NoSuchFieldError`, or `NoClassDefFoundError` | [`references/java/dependencies.md`](dependencies.md) |
| first requests are slow after a start or deploy, reducing Lambda cold-start time, or priming the SDK before a CRaC or Lambda SnapStart checkpoint | [`references/java/startup.md`](startup.md) |
| the code uploads or downloads S3 objects with `putObject`, `uploadPart`, or `getObject` (request and response bodies from files, streams, publishers, `InputStream`s), downloads from an S3 presigned URL, or transfers large objects or directories | [`references/java/s3.md`](s3.md) |
| sending, deleting, or changing the visibility of SQS messages at high volume, reducing the number of SQS requests, or using `SqsAsyncBatchManager` | [`references/java/sqs-batching.md`](sqs-batching.md) |
| waiting or polling until a resource, job, or execution reaches a state | [`references/java/waiters.md`](waiters.md) |
