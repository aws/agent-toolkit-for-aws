---
key: mq
name: Amazon MQ
kind: messaging
modes: emulator, stand_in
---

The emulator accepts brokers, configurations and users, so the Terraform applies. For a RabbitMQ broker it serves AMQP over TLS at the endpoint it reports. For an ActiveMQ broker only part of what it reports is served.

Verified by hand: v1.0.1509, from a container sharing the emulator's network: a RabbitMQ 3.13 broker reported `amqps://127.0.0.1:<port>`; pika connected over TLS with `/emulator/ca.pem` as the broker user, declared a queue, published a message and received it. An ActiveMQ 5.18 broker reported five endpoints (OpenWire, AMQP, STOMP, MQTT, WebSocket); only the STOMP port was listening.

## Conditions

For `emulator`:

- **RabbitMQ**: take the endpoint from `rehearse.py run -- aws mq describe-broker --broker-id <id>` after the rehearsal and pass it with `--set`. The client uses TLS with `/emulator/ca.pem` and the broker user the Terraform created; give that user's password variable this run's secret with `terraform --secret-var`.
- **ActiveMQ**: only when the application speaks STOMP. Check that the reported STOMP port accepts a connection in this rehearsal.

For `stand_in`: an ActiveMQ broker used over OpenWire, AMQP or MQTT, or a broker the application failed against in this rehearsal. Use a container of the same engine and major version.

## Limits

- Only declare, publish and get on one queue were checked on RabbitMQ. Exchanges, policies, clustering, the management API and broker reboots are not exercised.
- AWS's published tests note that the broker's certificate does not name the endpoint host (`fidelity/mq/data.fail.txt`): connect by 127.0.0.1.
