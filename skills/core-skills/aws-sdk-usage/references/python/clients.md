# Python: Clients, Resources, and Sessions

## Overview

Boto3 is the high-level Python SDK for AWS. It wraps botocore (the low-level SDK) and provides two interfaces: **clients** (low-level, one method per API operation) and **resources** (high-level, object-oriented). Choose between them deliberately.

## Client or resource

**Clients** map directly to AWS service APIs. Every service has a client. Responses are plain dicts.

**Resources** provide an object-oriented interface with attributes and actions. Only some services have resources: S3, DynamoDB, EC2, IAM, SQS, SNS, CloudFormation, CloudWatch, and Glacier. Resources marshal types automatically, which is especially useful for DynamoDB.

```python
import boto3

# Client: low-level, all services
s3_client = boto3.client("s3")
response = s3_client.list_buckets()
buckets = response["Buckets"]  # plain dicts

# Resource: high-level, select services
s3_resource = boto3.resource("s3")
for bucket in s3_resource.buckets.all():
    print(bucket.name)  # attribute access, not dict keys
```

Two limits of resources:

- **No new features.** The Boto3 team does not add new features to the resources interface. Newer service features are available only through the client interface. A resource exposes its client as `resource.meta.client`.
- **Not thread safe.** Do not share a resource instance across threads.

Use clients when you need full API coverage, a newer service feature, or the service has no resource interface. Resources can still simplify code where they exist, especially for DynamoDB and S3.

## Sessions and client creation

```python
import boto3

# Default session, created implicitly
client = boto3.client("s3")
resource = boto3.resource("dynamodb")

# Explicit session: use it to customize how clients are created,
# for example with an explicit profile or region.
session = boto3.Session(
    profile_name="my-profile",
    region_name="us-west-2",
)
client = session.client("s3")
```

Do not create clients inside loops: reuse a single client instance. Clients are thread safe and can be shared across threads once they are created.

## Making API calls

```python
# Client: pass parameters as keyword arguments, get dicts back
response = client.get_object(Bucket="my-bucket", Key="my-key")
data = response["Body"].read()

# Resource: use object methods and attributes
obj = s3_resource.Object("my-bucket", "my-key")
response = obj.get()
data = response["Body"].read()
```

Parameter names match the exact casing of the AWS API, which is typically PascalCase, not snake_case.
