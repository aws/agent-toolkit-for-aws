---
key: lambda
name: AWS Lambda
kind: compute
modes: emulator, not_available
---

The emulator runs the function's code when it is invoked, in a runtime of its own (no Python or Node.js needs to be installed). The function can call other emulated services with its AWS SDK, and its execution role decides what it may call.

Verified by hand: v1.0.1504: `python3.12` and `nodejs20.x` zip functions invoked through the API and through an HTTP API; a Python function used boto3 to write and read a DynamoDB item; third-party packages bundled in the zip (`requests`, `six`) imported; the same functions ran with the emulator inside a bare container. A function whose role lacked DynamoDB permissions got `AccessDeniedException`, and succeeded once the policy was attached.

## Conditions

- The function is a zip package on the Python or Node.js runtime. Another runtime or a container image was not verified: invoke the function once in the rehearsal and use `not_available` if it does not run.
- Something in the preview invokes it directly: the AWS API, a function URL, or an API Gateway HTTP API. See the limit on event sources.
- Its dependencies are in the deployment package the Terraform points at. Build the package the way the project does before the rehearsal; do not invent a build.

## Limits

- Event source mappings do not fire: SQS queues and DynamoDB streams never invoke the function, and EventBridge targets may not (tracked gaps). A function that only runs on events is `not_available`.
- The runtime is the emulator's. Packages with native extensions and less common standard-library behavior were not verified; a function that fails on import says so in its invoke result.
- The function's role was enforced for its DynamoDB calls. A missing permission can therefore surface as `AccessDeniedException` in the preview, which is a real finding about the role; a call that succeeds is still not proof the policy is right on AWS.
- The emulator runs function code on this machine without isolation. Run only code the user owns.
- Timeouts, memory limits, cold starts and concurrency are not representative.
- Seen in a rehearsal (v1.0.1504): a container-image function whose image is a placeholder digest is rejected with `InvalidParameterValueException: Source image ... does not exist`, as AWS would. It is a missing prerequisite (the image), and its schedule or trigger is then blocked.
