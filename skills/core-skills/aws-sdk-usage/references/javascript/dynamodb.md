# JavaScript v3: DynamoDB with lib-dynamodb

## Contents

- [DocumentClient](#documentclient)
- [Type mapping](#type-mapping)
- [Marshall options](#marshall-options)
- [Large numbers](#large-numbers)
- [Pagination (Scan and Query)](#pagination-scan-and-query)
- [Aggregated client](#aggregated-client)
- [Destroy](#destroy)

## DocumentClient

Use `@aws-sdk/lib-dynamodb` to work with native JavaScript types instead of AttributeValues. It marshals them to and from DynamoDB AttributeValues automatically.

```js
import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand, DeleteCommand } from "@aws-sdk/lib-dynamodb";

const client = DynamoDBDocumentClient.from(new DynamoDBClient({ region: "us-east-1" }));

// Put
await client.send(new PutCommand({ TableName: "MyTable", Item: { id: "1", name: "Alice", age: 30 } }));

// Get
const { Item } = await client.send(new GetCommand({ TableName: "MyTable", Key: { id: "1" } }));

// Query
const { Items } = await client.send(new QueryCommand({
  TableName: "MyTable",
  KeyConditionExpression: "id = :id",
  ExpressionAttributeValues: { ":id": "1" },
}));

// Delete
await client.send(new DeleteCommand({ TableName: "MyTable", Key: { id: "1" } }));
```

## Type mapping

| JS type | DynamoDB type |
|---|---|
| string | S |
| number / bigint / NumberValue | N |
| boolean | BOOL |
| null | NULL |
| Array | L |
| Object | M |
| Uint8Array / Buffer / Blob / File... | B |
| Set\<string\> | SS |
| Set\<number\> / Set\<bigint\> / Set\<NumberValue\> | NS |
| Set\<Uint8Array\> / Set\<Blob\>... | BS |

## Marshall options

```js
const client = DynamoDBDocumentClient.from(new DynamoDBClient({}), {
  marshallOptions: {
    removeUndefinedValues: true,      // strip undefined from objects and arrays
    convertEmptyValues: false,        // true converts "" and empty sets to NULL
    convertClassInstanceToMap: false,
    allowImpreciseNumbers: false,     // true allows numbers above MAX_SAFE_INTEGER (loses precision)
  },
  unmarshallOptions: {
    wrapNumbers: false,               // true returns NumberValue instead of a JS number
  },
});
```

## Large numbers

Numbers above `Number.MAX_SAFE_INTEGER` throw by default. Use `NumberValue` to keep precision:

```js
import { NumberValue, DynamoDBDocumentClient } from "@aws-sdk/lib-dynamodb";

await client.send(new PutCommand({
  TableName: "MyTable",
  Item: { id: "1", bigNum: NumberValue.from("1000000000000000000000.000000001") },
}));
```

Custom unmarshalling with `BigInt`: `wrapNumbers` runs for every number, and `BigInt` throws on decimals, so keep non-integers as strings:

```js
const client = DynamoDBDocumentClient.from(new DynamoDBClient({}), {
  unmarshallOptions: { wrapNumbers: (str) => (/^-?\d+$/.test(str) ? BigInt(str) : str) },
});
```

## Pagination (Scan and Query)

```js
import { paginateScan } from "@aws-sdk/lib-dynamodb";

for await (const page of paginateScan({ client }, { TableName: "MyTable", Limit: 100 })) {
  console.log(page.Items);
}
```

## Aggregated client

```js
import { DynamoDBDocument } from "@aws-sdk/lib-dynamodb";

const doc = DynamoDBDocument.from(new DynamoDBClient({}));
await doc.put({ TableName: "MyTable", Item: { id: "1" } });
await doc.get({ TableName: "MyTable", Key: { id: "1" } });
```

## Destroy

`ddbDocClient.destroy()` is a no-op. Call `destroy()` on the underlying `DynamoDBClient`.
