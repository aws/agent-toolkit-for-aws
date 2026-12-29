---
key: dynamodb
name: Amazon DynamoDB
kind: datastore
modes: emulator
---

Tables, indexes, reads, writes, queries and conditional writes through the AWS API.

Verified by hand: v1.0.1325: table with a global secondary index, put, query, conditional write failure; a table created in one Region was invisible from another.

## Conditions

- Use one Region for the Terraform, the preview and the application. The emulator keeps this service's resources apart per Region.

## Limits

- Streams do not invoke Lambda functions, and global tables are not implemented.
- Capacity, throttling and latency are not representative.
