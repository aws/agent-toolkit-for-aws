# Python: Amazon DynamoDB

## Contents

- [Overview](#overview)
- [Common pitfall: AttributeValue dicts](#common-pitfall-attributevalue-dicts)
- [Error handling](#error-handling)
- [CRUD operations](#crud-operations)
- [Query and scan](#query-and-scan)
- [Batch operations](#batch-operations)
- [Condition expressions](#condition-expressions)
- [Numbers and other types](#numbers-and-other-types)
- [Pagination for query and scan](#pagination-for-query-and-scan)

## Overview

Use the resource interface to work with native Python types instead of AttributeValue dicts. It marshals between Python types and DynamoDB's type system automatically:

```python
import boto3
from boto3.dynamodb.conditions import Key, Attr
from decimal import Decimal

table = boto3.resource("dynamodb").Table("my-table")
table.put_item(Item={"pk": "user#1", "name": "Alice", "age": 30})
item = table.get_item(Key={"pk": "user#1"}).get("Item")
```

Always prefer native Python types over low-level AttributeValue dicts. They are more idiomatic for Python developers, and the SDK handles the conversion and its edge cases for you.

## Common pitfall: AttributeValue dicts

If you see `{"id": {"S": "1"}, "count": {"N": "42"}}` instead of `{"id": "1", "count": 42}`, the code uses `boto3.client("dynamodb")`, which does not marshal types. Two options:

1. Use the **resource interface** (recommended): `Table` methods marshal types automatically.
2. Use the **resource's underlying client**, `boto3.resource("dynamodb").meta.client`. It is still a low-level DynamoDB client, but with handlers that convert Python types to and from the AttributeValue format:

```python
dynamodb = boto3.resource("dynamodb").meta.client  # instead of boto3.client("dynamodb")
response = dynamodb.get_item(TableName="my-table", Key={"pk": "user#1"})
item = response.get("Item")  # {"pk": "user#1", "name": "Alice"}: plain Python types
```

## Error handling

Typed exceptions are on `table.meta.client.exceptions`, not on the table:

```python
table = boto3.resource("dynamodb").Table("my-table")

try:
    table.put_item(
        Item=new_item,
        ConditionExpression=Attr("pk").not_exists(),
    )
except table.meta.client.exceptions.ConditionalCheckFailedException:
    # Actionable: another process created the item, so re-fetch it
    return table.get_item(Key={"pk": new_item["pk"]})["Item"]
```

## CRUD operations

```python
# Put item
table.put_item(Item={"pk": "user#1", "sk": "profile", "name": "Alice", "age": 30})

# Get item
response = table.get_item(Key={"pk": "user#1", "sk": "profile"})
item = response.get("Item")  # None if not found

# Update item
table.update_item(
    Key={"pk": "user#1", "sk": "profile"},
    UpdateExpression="SET #n = :name, age = :age",
    ExpressionAttributeNames={"#n": "name"},  # "name" is a reserved word
    ExpressionAttributeValues={":name": "Bob", ":age": 31},
)

# Delete item
table.delete_item(Key={"pk": "user#1", "sk": "profile"})

# Conditional write: only if the item doesn't exist
table.put_item(
    Item={"pk": "user#1", "sk": "profile", "name": "Alice"},
    ConditionExpression=Attr("pk").not_exists(),
)
```

## Query and scan

```python
# Query by partition key
response = table.query(
    KeyConditionExpression=Key("pk").eq("user#1"),
)

# Query with a sort key condition
response = table.query(
    KeyConditionExpression=Key("pk").eq("user#1") & Key("sk").begins_with("order#"),
)

# Query with a filter (applied after the read, still consumes RCUs)
response = table.query(
    KeyConditionExpression=Key("pk").eq("user#1"),
    FilterExpression=Attr("status").eq("active"),
)

# Query a GSI
response = table.query(
    IndexName="gsi-email",
    KeyConditionExpression=Key("email").eq("alice@example.com"),
)

# Reverse order
response = table.query(
    KeyConditionExpression=Key("pk").eq("user#1"),
    ScanIndexForward=False,  # descending sort key order
)

# Projection: return only some attributes
response = table.query(
    KeyConditionExpression=Key("pk").eq("user#1"),
    ProjectionExpression="pk, sk, #n",
    ExpressionAttributeNames={"#n": "name"},
)

# Full table scan (expensive: prefer query when possible)
response = table.scan()
items = response["Items"]

# Scan with a filter
response = table.scan(
    FilterExpression=Attr("age").gte(18) & Attr("status").eq("active"),
)
```

## Batch operations

```python
# Batch write: chunks into 25-item batches and retries unprocessed items automatically
with table.batch_writer() as batch:
    for item in items:
        batch.put_item(Item=item)

    # Deletes work too
    batch.delete_item(Key={"pk": "user#old", "sk": "profile"})

# Batch get across tables: call it on the resource, not the table
dynamodb = boto3.resource("dynamodb")
response = dynamodb.batch_get_item(
    RequestItems={
        "my-table": {
            "Keys": [
                {"pk": "user#1", "sk": "profile"},
                {"pk": "user#2", "sk": "profile"},
            ],
        }
    }
)
items = response["Responses"]["my-table"]
```

## Condition expressions

Always use the `Key` and `Attr` condition builders with the resource interface. Do not hand-build expression strings or `ExpressionAttributeNames` and `ExpressionAttributeValues` when a condition builder can do it:

```python
# Right: condition builders handle serialization and placeholders
table.put_item(
    Item=item,
    ConditionExpression=Attr("pk").not_exists(),
)

# Wrong: manual string building defeats the purpose of the resource interface
table.put_item(
    Item=item,
    ConditionExpression="attribute_not_exists(#pk)",
    ExpressionAttributeNames={"#pk": "pk"},
)
```

```python
from boto3.dynamodb.conditions import Key, Attr

# Key conditions (KeyConditionExpression in query)
Key("pk").eq("value")
Key("sk").begins_with("prefix")
Key("sk").between("a", "z")
Key("sk").lt("value")
Key("sk").lte("value")
Key("sk").gt("value")
Key("sk").gte("value")

# Attribute conditions (FilterExpression and ConditionExpression)
Attr("field").eq("value")
Attr("field").ne("value")
Attr("field").lt(10)
Attr("field").lte(10)
Attr("field").gt(10)
Attr("field").gte(10)
Attr("field").begins_with("prefix")
Attr("field").between(1, 100)
Attr("field").is_in(["a", "b", "c"])
Attr("field").exists()
Attr("field").not_exists()
Attr("field").contains("substring")  # works on strings, lists, and sets
Attr("field").size().gt(3)           # size() needs a comparison after it

# Combine with & (AND), | (OR), ~ (NOT)
(Attr("age").gte(18)) & (Attr("status").eq("active"))
(Attr("role").eq("admin")) | (Attr("role").eq("superadmin"))
~Attr("deleted").exists()

# Nested attributes
Attr("address.city").eq("Seattle")
```

`Attr("field").size()` on its own is not a valid condition: call a comparison method on it, such as `.gt()`, `.lte()`, or `.eq()`.

## Numbers and other types

The resource interface converts types automatically:

| Python type | DynamoDB type |
|---|---|
| `str` | S |
| `int`, `Decimal` | N |
| `bytes`, `bytearray` | B |
| `bool` | BOOL |
| `None` | NULL |
| `list` | L |
| `dict` | M |
| `set` of `str` | SS |
| `set` of `int` or `Decimal` | NS |
| `set` of `bytes` | BS |

**Use `Decimal` for numbers that are not integers, and build it from a string.** Boto3 does not accept `float`. `Decimal(float)` fails too, because Boto3's DynamoDB decimal context traps `Inexact` and `Rounded`:

```python
import json
from decimal import Decimal

# Exact
table.put_item(Item={"pk": "1", "price": Decimal("19.99")})

# TypeError: Float types are not supported. Use Decimal types instead.
table.put_item(Item={"pk": "1", "price": 19.99})

# decimal.Inexact: the float 19.99 is 19.989999999999998436... in binary
table.put_item(Item={"pk": "1", "price": Decimal(19.99)})

# From a float you already have, or from JSON
price = Decimal(str(19.99))
item = json.loads(body, parse_float=Decimal)
```

With the low-level client, convert with `TypeSerializer` and `TypeDeserializer`:

```python
from boto3.dynamodb.types import TypeSerializer, TypeDeserializer

serializer = TypeSerializer()
deserializer = TypeDeserializer()

# Python value to DynamoDB format
serializer.serialize("hello")     # {"S": "hello"}
serializer.serialize(42)          # {"N": "42"}
serializer.serialize(True)        # {"BOOL": True}

# DynamoDB format to Python value
deserializer.deserialize({"S": "hello"})  # "hello"
deserializer.deserialize({"N": "42"})     # Decimal("42")
```

## Pagination for query and scan

DynamoDB returns up to 1 MB per call. Use the resource's underlying client to get paginators with marshalled types:

```python
dynamodb = boto3.resource("dynamodb").meta.client
paginator = dynamodb.get_paginator("query")
for page in paginator.paginate(
    TableName="my-table",
    KeyConditionExpression="pk = :pk",
    ExpressionAttributeValues={":pk": "user#1"},  # marshalled automatically, no {"S": ...}
):
    for item in page["Items"]:
        print(item)
```
