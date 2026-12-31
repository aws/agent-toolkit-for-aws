---
key: ecs
name: Amazon ECS and AWS Fargate
kind: compute
modes: container, not_available
---

The emulator accepts clusters, task definitions and services, so the generated Terraform applies. It does not run your image: the preview runs each service as a real container beside the emulator.

Verified by hand: v1.0.1504: a task running `pg_isready` stopped with "provides no program named pg_isready"; a task running AWS CLI commands performed only the first.

## Conditions

- The service has a Dockerfile or a pullable Linux image.
- The container can share the emulator's network (see preview.md), so it reaches the emulator and emulated databases at 127.0.0.1.

## Limits

- The emulator performs a container's declared program itself and knows only a few programs. A task that starts an application reports that it "performed none of the program this container declared", so a RUNNING task in the emulator says nothing about your code.
- Task IP addresses, public or private, are not reachable from the host.
- Task roles, secret injection, health-check replacement, scaling and deployments are not exercised.
- Seen in a rehearsal (v1.0.1504): `aws_ecs_express_gateway_service` (ECS Express Mode) is rejected while Terraform waits for the service (`DescribeServiceDeployments: InvalidParameterException: The Service ARN provided is invalid`). The preview does not depend on it, because the services run as containers beside the emulator. Report it as something to confirm with a real apply.
