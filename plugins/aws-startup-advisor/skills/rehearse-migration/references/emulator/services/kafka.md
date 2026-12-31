---
key: kafka
name: Amazon MSK
kind: messaging
modes: emulator, stand_in
---

The emulator accepts clusters and configurations, so the Terraform applies, and it serves the Kafka protocol at the bootstrap brokers it reports. Use it first.

Verified by hand: v1.0.1509, from a container sharing the emulator's network: a two-broker cluster (Kafka 3.8.x, unauthenticated, TLS and plaintext) reported bootstrap brokers at 127.0.0.1 on ports the emulator picks; kafka-python created a topic, produced a record and consumed it in a consumer group, over plaintext and over TLS with `/emulator/ca.pem`.

## Conditions

For `emulator`:

- Take the brokers from `rehearse.py run -- aws kafka get-bootstrap-brokers --cluster-arn <arn>` after the rehearsal, and pass them with `--set`. Use the TLS string with `/emulator/ca.pem` as the certificate authority when the application connects over TLS.
- Create the topics the application expects, the way the project does: a new MSK cluster does not create topics on first use, and neither does the emulator.
- The application connects unauthenticated or over TLS. For SASL/SCRAM or IAM authentication read the limits first.

For `stand_in`: the application failed against the emulated brokers in this rehearsal. Use a Kafka container in KRaft mode and quote the error.

## Limits

- AWS's published tests fail for produce and consume with SCRAM and with IAM authentication, for consumer-group offsets across a rebalance, for transactional abort visibility and for the record size limit (`fidelity/kafka/data.fail.txt`). An application that depends on one of these is evidence only once it ran in this rehearsal.
- Every broker is reported at the same address and port; partition placement, broker failure and replication are not exercised.
