---
key: sqs
name: Amazon SQS
kind: messaging
modes: emulator
---

Queues, FIFO ordering and deduplication, visibility timeouts and delayed delivery through the AWS API.

Verified by hand: v1.0.1325: send, receive, delete, FIFO order and deduplication, redelivery after the visibility timeout, 10-second delayed delivery from a Java application.

## Limits

- A queue does not invoke a Lambda function through an event source mapping.
