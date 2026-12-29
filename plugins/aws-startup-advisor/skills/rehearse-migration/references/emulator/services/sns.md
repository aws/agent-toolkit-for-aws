---
key: sns
name: Amazon SNS
kind: messaging
modes: emulator
---

Topics, subscriptions and delivery to SQS queues.

Verified by hand: v1.0.1325: publish to a topic reached a subscribed queue once the queue policy allowed it, and did not before.

## Conditions

- An SQS subscription delivers only when the queue policy allows the topic, as on AWS.

## Limits

- Email, SMS and mobile push go nowhere.
