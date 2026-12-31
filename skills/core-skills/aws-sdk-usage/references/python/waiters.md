# Python: Waiters

## Contents

- [Overview](#overview)
- [Using waiters](#using-waiters)
- [Common waiters](#common-waiters)
- [Waiter errors](#waiter-errors)
- [Custom waiters](#custom-waiters)

## Overview

Waiters poll an AWS operation until a resource reaches a desired state or the waiter gives up. Use a built-in waiter when the client has one, and a custom waiter model when it does not.

## Using waiters

```python
import boto3

ec2 = boto3.client("ec2")

# Start an instance
ec2.start_instances(InstanceIds=["i-1234567890abcdef0"])

# Wait until it's running
waiter = ec2.get_waiter("instance_running")
waiter.wait(
    InstanceIds=["i-1234567890abcdef0"],
    WaiterConfig={
        "Delay": 15,        # seconds between polls (default varies by waiter)
        "MaxAttempts": 40,  # max poll attempts (default varies by waiter)
    },
)
```

| `WaiterConfig` key | Description |
|---|---|
| `Delay` | Seconds between polling attempts |
| `MaxAttempts` | Maximum number of polling attempts before raising `WaiterError` |

Both are optional and override the waiter's built-in defaults.

## Common waiters

| Service | Waiter | Polls until |
|---|---|---|
| S3 | `bucket_exists` | HeadBucket succeeds |
| S3 | `bucket_not_exists` | HeadBucket returns 404 |
| S3 | `object_exists` | HeadObject succeeds |
| S3 | `object_not_exists` | HeadObject returns 404 |
| EC2 | `instance_running` | Instance state is "running" |
| EC2 | `instance_stopped` | Instance state is "stopped" |
| EC2 | `instance_terminated` | Instance state is "terminated" |
| RDS | `db_instance_available` | DB instance is "available" |
| CloudFormation | `stack_create_complete` | Stack status is CREATE_COMPLETE |
| CloudFormation | `stack_delete_complete` | Stack no longer exists |

List the waiters a client has:

```python
client.waiter_names  # ["bucket_exists", "bucket_not_exists", ...]
```

## Waiter errors

```python
from botocore.exceptions import WaiterError

try:
    waiter = s3.get_waiter("object_exists")
    waiter.wait(Bucket="bucket", Key="key")
except WaiterError as e:
    print(f"Waiter failed: {e}")
    # e.last_response holds the last polling response
```

A `WaiterError` is raised when:

- `MaxAttempts` is exceeded without reaching the desired state
- the waiter enters a terminal failure state (for example, the resource entered an unrecoverable state)

## Custom waiters

Check `client.waiter_names` before writing one: many services ship built-in waiters (Lambda, for example, has `function_active`, `function_active_v2`, `function_updated`, `function_updated_v2`, `function_exists`, and `published_version_active`). Some services have none, for example Step Functions, Athena, Glue, and CodeBuild. For those, define a custom waiter model and build it with `create_waiter_with_client` instead of hand-writing a `time.sleep` polling loop:

```python
import boto3
from botocore.waiter import WaiterModel, create_waiter_with_client

waiter_config = {
    "version": 2,
    "waiters": {
        "ExecutionComplete": {
            "operation": "DescribeExecution",
            "delay": 5,
            "maxAttempts": 20,
            "acceptors": [
                {"matcher": "path", "argument": "status", "expected": "SUCCEEDED", "state": "success"},
                {"matcher": "path", "argument": "status", "expected": "FAILED", "state": "failure"},
                {"matcher": "path", "argument": "status", "expected": "TIMED_OUT", "state": "failure"},
                {"matcher": "path", "argument": "status", "expected": "ABORTED", "state": "failure"},
            ],
        }
    },
}

sfn = boto3.client("stepfunctions")
waiter_model = WaiterModel(waiter_config)
waiter = create_waiter_with_client("ExecutionComplete", waiter_model, sfn)
waiter.wait(executionArn=execution_arn)
```

The waiter's time limit is `delay` × `maxAttempts`. For "poll every 10 seconds, give up after 30 minutes", set `delay` 10 and `maxAttempts` 180, in the model or per call with `WaiterConfig={"Delay": 10, "MaxAttempts": 180}`. Do not add a wall-clock deadline, wrap the operation, or poll in a `time.sleep` loop on top. Build the waiter with `create_waiter_with_client`, not by constructing `botocore.waiter.Waiter` directly. On `WaiterError`, `e.last_response` is the last polled response: `e.last_response.get("status")` is the terminal status when a failure acceptor matched, or the last in-progress status when `maxAttempts` ran out.

### Acceptor matchers

| Matcher | Description |
|---|---|
| `path` | JMESPath expression against the response |
| `pathAll` | All items in a JMESPath list must match |
| `pathAny` | Any item in a JMESPath list must match |
| `status` | HTTP status code |
| `error` | Error code string |
