# JavaScript v3: Schemas for Runtime Validation and Serialization

## Overview

Schemas (v3.953.0 and later) are runtime objects that describe the data structures of modeled shapes. The SDK uses them internally for serialization and deserialization, and you can use them for runtime validation or for serialization to non-default formats. Basic SDK usage does not need them.

Each exported interface has a corresponding schema whose name ends in `$`:

```ts
import { type PutBucketAclRequest, PutBucketAclRequest$ } from "@aws-sdk/client-s3";
```

## Use case 1: runtime validation

```ts
import { NormalizedSchema } from "@smithy/core/schema";

const $ = NormalizedSchema.of(PutBucketAclRequest$);
// Use $.isStringSchema(), $.isStructSchema(), $.structIterator(), and so on
// to walk the schema and validate an object at runtime.
```

This is useful when accepting unknown user input. Schemas do not include required-member or numeric-range constraints, by design: the SDK favors server-side validation.

## Use case 2: serialization to non-default formats

```ts
import { JsonCodec } from "@aws-sdk/core/protocols";
import { PutItemInput$ } from "@aws-sdk/client-dynamodb";

const codec = new JsonCodec({ timestampFormat: { useTrait: true, default: 7 }, jsonName: false });
const serializer = codec.createSerializer();
serializer.write(PutItemInput$, myData);
const json = serializer.flush(); // the DynamoDB input as a JSON string

const deserializer = codec.createDeserializer();
const result = await deserializer.read(PutItemInput$, json);
```

A schema is required, rather than dynamic heuristics, because serialized representations can be ambiguous: a number could be a timestamp, and a base64 string could be a `Uint8Array`. CBOR is also supported, through `CborCodec` from `@smithy/core/cbor`.
