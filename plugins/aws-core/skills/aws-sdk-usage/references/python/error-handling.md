# Python: Error Handling and Script Structure

## Contents

- [Overview](#overview)
- [Catch typed exceptions from the client](#catch-typed-exceptions-from-the-client)
- [ClientError anatomy](#clienterror-anatomy)
- [Common botocore exceptions](#common-botocore-exceptions)
- [Actionable catches](#actionable-catches)
- [Script structure and the top-level catch-all](#script-structure-and-the-top-level-catch-all)
- [What not to do](#what-not-to-do)
- [Common errors](#common-errors)

## Overview

Only catch an exception when you have something actionable to do: return a fallback value, retry, or take a different code path. Catching an exception just to print and swallow it is wrong: it hides the real error and keeps callers from reacting. Let exceptions propagate by default. The caller, or a top-level handler, is in a better position to decide what to do.

## Catch typed exceptions from the client

When you do catch, prefer the typed exceptions on the client's `exceptions` attribute over a generic `ClientError` with string code matching:

```python
lambda_client = boto3.client("lambda")

def get_function_config(name: str) -> dict | None:
    """Return the function configuration, or None if it doesn't exist."""
    try:
        return lambda_client.get_function_configuration(FunctionName=name)
    except lambda_client.exceptions.ResourceNotFoundException:
        return None  # actionable: convert a missing function to None
    # Everything else propagates; the caller or main() handles it
```

Typed exceptions are generated from the service model and subclass `ClientError`, so a `ClientError` catch still works as a fallback. List the exceptions a client has:

```python
print([e for e in dir(s3.exceptions) if not e.startswith("_")])
```

## ClientError anatomy

`botocore.exceptions.ClientError` is the base exception for all AWS API errors. It lives in botocore, not Boto3:

```python
from botocore.exceptions import ClientError

try:
    client.describe_instances(InstanceIds=["i-nonexistent"])
except ClientError as e:
    error = e.response["Error"]
    metadata = e.response["ResponseMetadata"]

    error["Code"]               # "InvalidInstanceID.NotFound"
    error["Message"]            # "The instance ID 'i-nonexistent' does not exist"
    metadata["HTTPStatusCode"]  # 400
    metadata["RequestId"]       # AWS request ID for support cases
```

Use generic `ClientError` only as a catch-all in a top-level error handler, not in business logic functions.

## Common botocore exceptions

```python
from botocore.exceptions import (
    ClientError,              # AWS API returned an error response
    NoCredentialsError,       # no credentials found in the chain
    PartialCredentialsError,  # incomplete credentials (for example a key without a secret)
    NoRegionError,            # no region configured
    ParamValidationError,     # invalid parameters, raised before the request is sent
    EndpointConnectionError,  # could not connect to the endpoint
    ConnectTimeoutError,      # connection timed out
    ReadTimeoutError,         # read timed out waiting for the response
    WaiterError,              # waiter reached max attempts without success
)
```

`ParamValidationError` is raised locally before any network request: the parameters failed botocore's client-side validation.

## Actionable catches

### Convert a missing resource to a return value

```python
def get_item(table, key: dict) -> dict | None:
    response = table.get_item(Key=key)
    return response.get("Item")  # None if missing, no exception needed

def head_object(client, bucket: str, key: str) -> dict | None:
    try:
        return client.head_object(Bucket=bucket, Key=key)
    except client.exceptions.ClientError as e:
        if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise
```

### Conditional put race

```python
try:
    table.put_item(
        Item=new_item,
        ConditionExpression=Attr("pk").not_exists(),
    )
except table.meta.client.exceptions.ConditionalCheckFailedException:
    # Another writer got there first: fetch what they wrote
    return table.get_item(Key={"pk": new_item["pk"]})["Item"]
```

### Create a bucket if it does not exist

Outside us-east-1, creating a bucket you already own raises `BucketAlreadyOwnedByYou`, so you can catch it:

```python
try:
    client.create_bucket(
        Bucket="my-bucket",
        CreateBucketConfiguration={"LocationConstraint": "us-west-2"},
    )
except client.exceptions.BucketAlreadyOwnedByYou:
    pass  # already exists, that's fine
```

**In us-east-1 this pattern does not work.** S3 never raises `BucketAlreadyOwnedByYou` there: re-creating a bucket you already own returns 200 OK and resets the bucket's access control lists (ACLs). In us-east-1, check whether the bucket exists (for example with `head_bucket`) before calling `create_bucket`.

## Script structure and the top-level catch-all

When you write a script that uses `boto3` or `botocore`, keep `if __name__ == "__main__"` to a single function call. Argument parsing, error presentation, and exit codes belong in `main()`, not in business logic functions. `main()` is the right place for a generic catch-all that presents errors cleanly. Keep the catch-all to `ClientError`; other exceptions such as `NoCredentialsError` already have clear messages and can propagate:

```python
import argparse
import sys

from botocore.exceptions import ClientError

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("bucket")
    args = parser.parse_args()

    try:
        do_the_work(args.bucket)
        return 0
    except ClientError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
```

Never call `sys.exit()` from a business logic function: it makes the function untestable and unusable as a library. Raise an exception or return an error value instead, and let `main()` decide how to present it.

## What not to do

```python
# Wrong: catching just to print and swallow
try:
    client.describe_table(TableName=name)
except client.exceptions.ResourceNotFoundException:
    print("Table not found")     # swallowed: the caller has no idea it failed
except NoCredentialsError:
    print("No credentials")      # swallowed
except EndpointConnectionError:
    print("Can't connect")       # swallowed

# Wrong: sys.exit() from a business logic function
def process_queue(queue_url):
    if not queue_url:
        print("No queue URL provided")
        sys.exit(1)              # untestable, unusable as library code
```

## Common errors

| Error | Cause | Fix |
|---|---|---|
| `ImportError: cannot import name 'ClientError' from 'boto3.exceptions'` | `ClientError` is not in `boto3.exceptions` | `from botocore.exceptions import ClientError` |
