# Sign in to AWS for live prices

> Canonical text, vendored into each migration skill
> (`references/vendored/migration/aws-sign-in-nudge.md`). Each skill's Discover phase follows it
> in the main window when it builds its completion message. It is a note: it never blocks
> Discover, gates a phase or writes a file. The offer to read measured Region prices, and its
> `region-rates.json` record, stay at Estimate (`references/vendored/pricing/region-rates.md`).

## Step 1: Check the sign-in

Call the AWS MCP Server tool `aws___run_script` with this `code`:

```python
result = {"signed_in": True}
result
```

- It returns `{"signed_in": true}`: show the signed-in line below.
- It fails with `Authentication failed`: show the signed-out text below.
- Anything else, including a missing tool (the host has not connected the plugin's `aws-mcp`
  server) or any other error: show nothing. Signing in would not help, and Estimate handles it.

## Signed-in line

> You're signed in to AWS, so if your target Region is a commercial Region outside us-east-1, I
> can use live prices for it when I build your cost estimate.

## Signed-out text

> **Sign in to AWS for live prices.** If your target AWS Region is a commercial Region outside
> us-east-1 (not GovCloud or China), I can read current AWS prices for it when I build your cost
> estimate, instead of using cached, Region-adjusted rates. Want me to run `aws login` now? It
> needs AWS CLI 2.32.0 or later, opens your browser, and if you don't have an AWS account yet,
> the same page lets you create one. If your organization uses IAM Identity Center, tell me the
> profile name and I'll run `aws sso login --profile <name>` instead. Or skip it: the plan still
> works with the adjusted prices.

Do not wait for an answer: carry on into the next phase in the same turn.

## If the user says yes

1. If the `signing-in-to-aws` skill is available, follow it instead of the steps below.
2. Run `aws --version`. `aws login` needs AWS CLI 2.32.0 or later. When it is missing or older,
   link the [AWS CLI installation guide](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)
   and carry on; do not install or update the CLI yourself.
3. Run `aws login` (or `aws sso login --profile <name>`) in the user's local shell, not through
   an MCP tool. Their yes is the confirmation. The command waits for the whole browser flow, so
   leave it running until it exits.
4. When it exits, run Step 1 once more. Signed in: say so in one line. Otherwise carry on; the
   Estimate offer asks again.

Never ask for an access key or a password in the chat, and never write credentials to a file.
