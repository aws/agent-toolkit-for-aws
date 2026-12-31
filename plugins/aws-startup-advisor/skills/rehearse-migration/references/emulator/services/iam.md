---
key: iam
name: AWS IAM
kind: other
modes: emulator
---

Roles, policies and attachments are stored, so the Terraform applies.

Not verified by hand. This rests on the published scores alone.

## Limits

- Do not treat the preview as evidence about permissions. The emulator does not evaluate policies as AWS does: most calls AWS would deny succeed.
- One exception was observed: a Lambda function's execution role was enforced for its DynamoDB calls. An `AccessDeniedException` inside a function is worth reporting; its absence proves nothing.
