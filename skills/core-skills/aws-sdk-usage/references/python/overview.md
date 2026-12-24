# Python (Boto3) References

## Overview

Topic index for the AWS SDK for Python (Boto3 and botocore). Before writing or changing SDK code, read every file whose condition applies. The paths in the second column are relative to the skill root; when the skill was loaded through `retrieve_skill`, pass that path as the `file` parameter.

| Read when | File |
|---|---|
| creating clients, resources, or sessions, choosing between a client and a resource, sharing SDK objects across threads, or calling any operation | [`references/python/clients.md`](clients.md) |
| setting retries, timeouts, connection pool size, endpoints, proxies, S3 addressing, or the user agent through `botocore.config.Config`, or turning on SDK debug logging | [`references/python/configuration.md`](configuration.md) |
| choosing how the code gets credentials: profiles, assumed roles, web identity, SSO, login sessions, or credential environment variables | [`references/python/credentials.md`](credentials.md) |
| catching `ClientError`, typed client exceptions, or botocore exceptions, or structuring a script's `main()` | [`references/python/error-handling.md`](error-handling.md) |
| calling any operation that can return more than one page of results | [`references/python/pagination.md`](pagination.md) |
| waiting for a resource to reach a state, including services or operations without a built-in waiter | [`references/python/waiters.md`](waiters.md) |
| writing any Python code that uses Amazon S3: uploads, downloads, `TransferConfig`, streaming bodies, presigned URLs, or copies | [`references/python/s3.md`](s3.md) |
| writing any Python code that uses Amazon DynamoDB: items, queries, scans, condition expressions, batch operations, or number and type handling | [`references/python/dynamodb.md`](dynamodb.md) |
