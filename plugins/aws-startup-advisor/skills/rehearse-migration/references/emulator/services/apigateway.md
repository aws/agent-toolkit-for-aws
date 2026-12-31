---
key: apigateway
name: Amazon API Gateway (REST)
kind: edge
modes: not_available
---

The emulator accepts REST APIs, stages and integrations, and the published tests show stage endpoints answering. A REST API in front of Lambda was not verified by hand; the HTTP API equivalent was (see `apigatewayv2.md`).

Not verified by hand. This rests on the published tests alone.

## Limits

- Treat it as `not_available` until one request through the stage is seen to reach the function in the rehearsal. If it does, say in the report that this rests on that single check.
- An API in front of a container the preview runs has nothing to integrate with: the browser reaches the container's port directly.
