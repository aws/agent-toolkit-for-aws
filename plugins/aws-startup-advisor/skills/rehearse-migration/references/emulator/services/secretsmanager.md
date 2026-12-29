---
key: secretsmanager
name: AWS Secrets Manager
kind: secrets
modes: emulator
---

Secrets and their values through the AWS API.

Verified by hand: v1.0.1325: create, put a new value, read it back.

## Limits

- Rotation never runs.
- ECS secret injection is not exercised: the preview passes values to containers by environment variable.
