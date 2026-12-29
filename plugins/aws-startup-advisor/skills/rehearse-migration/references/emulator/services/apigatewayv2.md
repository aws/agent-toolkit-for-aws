---
key: apigatewayv2
name: Amazon API Gateway (HTTP and WebSocket)
kind: edge
modes: emulator, not_available
---

For an HTTP API in front of Lambda functions, the emulator serves the API on a local address and invokes the function for each request. Together with Lambda and DynamoDB this is a whole serverless application the user can call.

Verified by hand: v1.0.1504: an HTTP API with a Lambda proxy integration answered `GET /hello` with the function's response; the event carried the request path and method.

## Conditions

For `emulator` (all must hold; otherwise use `not_available`):

- Every integration is a Lambda function that is itself `emulator`. An API in front of a container the preview runs has nothing to integrate with: use `not_available` and let the browser reach the container's port.
- The emulator runs natively on Linux (`references/start-emulator.md`). The API listens on `https://127.0.0.1:<port>` with a port the emulator picks; inside a container that port is not published, so the host cannot reach it.
- Take the address from the API's `ApiEndpoint` (a Terraform output in `rehearsal-report.json`, or `python3 "<SKILL_BASE>/scripts/rehearse.py" run --run-dir .migration/<id> -- aws apigatewayv2 get-apis`; never a bare `aws` command, which would ask the user's real account). Put it in the plan's `preview_url` after the rehearsal.

## Limits

- The endpoint uses the emulator's own certificate. A browser shows a certificate warning; `curl` needs `--cacert ~/.aws/emulator/<port>/ca.pem`. Tell the user before they open it.
- WebSocket APIs, custom domains, JWT and Lambda authorizers, throttling and CORS behavior were not verified.
