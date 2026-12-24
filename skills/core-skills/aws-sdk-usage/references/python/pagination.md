# Python: Pagination

## Contents

- [Overview](#overview)
- [Paginators](#paginators)
- [Pagination configuration](#pagination-configuration)
- [JMESPath filtering with search()](#jmespath-filtering-with-search)
- [Common paginated operations](#common-paginated-operations)
- [Resource collections](#resource-collections)

## Overview

Most `list_*`, `describe_*`, and `get_*` operations that return collections are paginated. Never loop manually on `NextToken`: use a paginator.

## Paginators

When you only need specific fields, use `.search()` with a JMESPath expression to extract and flatten them across pages:

```python
iam = boto3.client("iam")
paginator = iam.get_paginator("list_users")
for name in paginator.paginate().search("Users[].UserName"):
    print(name)

# Filter and project
for arn in paginator.paginate().search("Users[?Path == '/admin/'][].Arn"):
    print(arn)

ec2 = boto3.client("ec2")
paginator = ec2.get_paginator("describe_instances")
for instance_id in paginator.paginate().search("Reservations[].Instances[].InstanceId"):
    print(instance_id)
```

When you need the full response object per item, or per-page control (for example counting pages or batching by page), iterate the pages directly:

```python
for page in paginator.paginate():
    for reservation in page.get("Reservations", []):
        for instance in reservation.get("Instances", []):
            process(instance)
```

Check whether an operation supports pagination:

```python
ec2.can_paginate("describe_instances")  # True
```

## Pagination configuration

Control page size and total items with `PaginationConfig`:

```python
paginator = client.get_paginator("list_objects_v2")
pages = paginator.paginate(
    Bucket="my-bucket",
    PaginationConfig={
        "PageSize": 100,        # items per API call
        "MaxItems": 500,        # total items across all pages
        "StartingToken": None,  # resume from a previous NextToken
    },
)
```

- `PageSize` controls the `MaxKeys`, `MaxResults`, or `Limit` parameter sent to the API.
- `MaxItems` stops iteration after this many items in total and provides a `NextToken` for resuming.
- The paginator uses the correct token parameter name for each service automatically.

## JMESPath filtering with search()

```python
paginator = client.get_paginator("list_objects_v2")
page_iterator = paginator.paginate(Bucket="my-bucket")

# Flatten all keys across all pages
for key in page_iterator.search("Contents[].Key"):
    print(key)

# Filter with JMESPath expressions
large_objects = page_iterator.search(
    "Contents[?Size > `1048576`].{Key: Key, Size: Size}"
)
```

`.search()` returns a generator that yields individual items, not pages, so you do not handle page boundaries.

## Common paginated operations

| Service | Operation | Result key |
|---|---|---|
| S3 | `list_objects_v2` | `Contents` |
| S3 | `list_buckets` | `Buckets` |
| DynamoDB | `scan` | `Items` |
| DynamoDB | `query` | `Items` |
| EC2 | `describe_instances` | `Reservations` |
| IAM | `list_users` | `Users` |
| Lambda | `list_functions` | `Functions` |
| CloudWatch Logs | `describe_log_groups` | `logGroups` |

`list_buckets` is paginated: use its paginator rather than assuming one response holds every bucket. A request without `MaxBuckets` (or a continuation token, prefix, or bucket region) is unpaginated, and S3 rejects unpaginated requests for accounts with a general purpose bucket quota above 10,000, so pass `PaginationConfig={"PageSize": 1000}` to the paginator.

## Resource collections

Resource collection methods paginate automatically:

```python
s3 = boto3.resource("s3")
bucket = s3.Bucket("my-bucket")

# .all() paginates automatically
for obj in bucket.objects.all():
    print(obj.key)

# .filter() also paginates
for obj in bucket.objects.filter(Prefix="logs/"):
    print(obj.key)

# .limit() limits the total results
for obj in bucket.objects.limit(100):
    print(obj.key)
```
