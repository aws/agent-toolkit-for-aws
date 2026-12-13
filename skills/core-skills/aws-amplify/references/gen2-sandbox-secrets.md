# Gen 2: Sandbox and Secrets

`npx ampx sandbox --once` deploys the per-developer cloud sandbox and writes `amplify_outputs.json`; `npx ampx sandbox secret set MY_API_KEY` prompts for the value in a terminal and otherwise reads it from stdin. Common mistakes: no `--once` in agent/CI (hangs); `npm run dev` before `amplify_outputs.json` exists; hardcoded or echoed secrets; sandbox secrets expected in hosted branches.

## Sandbox

`npx ampx sandbox` deploys a personal, per-developer cloud sandbox (real AWS resources in your account, NOT local emulation) and writes `amplify_outputs.json` to the project root. Without `--once` it watches `amplify/` and redeploys on change.

```bash
npx ampx sandbox                                 # watch mode (terminal 1); npm run dev in terminal 2
AWS_REGION=us-east-1 npx ampx sandbox --once     # deploy once and exit
npx ampx sandbox --once --outputs-format dart --outputs-out-dir lib   # Flutter
npx ampx sandbox delete                          # tear down
```

- You MUST use `--once` in agent, CI and other non-interactive shells; the watcher never exits.
- You MUST run the sandbox, and wait for `amplify_outputs.json`, before the first `npm run dev`; otherwise the outputs import resolves to nothing and the app does not compile.
- First run in a new account/region: the sandbox stops without deploying and opens (or prints) an Amplify console bootstrap URL; bootstrap the region there with a principal allowed to create the CDK bootstrap stack (if the current role can't, ask the user to), then run `npx ampx sandbox --once` again.
- `[InvalidCredentialError] Failed to load default AWS region` is a missing region, not credentials: `export AWS_REGION=us-east-1`.
- Each sandbox creates an AppSync API, which counts against the account's AppSync API quota in that Region (`aws service-quotas list-service-quotas --service-code appsync` shows it); orphaned sandboxes cause `LimitExceededException`: delete unused APIs or raise the quota (Service Quotas).

## Secrets and environment variables

Backend code references secrets with `secret('NAME')` (functions, OAuth providers). Sandbox and hosted secrets are separate: sandbox secrets are NOT available in hosted branch environments.

```bash
npx ampx sandbox secret set MY_API_KEY   # prompts in a terminal, else reads stdin; sandbox only
npx ampx sandbox secret list             # also: npx ampx sandbox secret remove MY_API_KEY
```

- In a terminal it prompts for the value (hidden). With stdin redirected it reads stdin to the end and stores it as given, a trailing newline included, so pipe it without one: `printf %s "$MY_API_KEY" | npx ampx sandbox secret set MY_API_KEY`. You MUST NOT put the value itself on the command line (shell history, `/proc`) or echo it; when only the user has the value, hand them the command to run in their terminal.
- Branch (Amplify Hosting) secrets are set in the Amplify console (**Hosting > Secrets**, **Manage secrets**), per branch or for all branches; `ampx sandbox secret` reaches only the sandbox.
- `npx ampx secret set NAME` exists only in ampx 1.10+, for self-managed hosting deployed with `npx ampx deploy`; it has no `--branch` or `--app-id`.
- Non-secret variables: `aws amplify update-app --app-id "$APP_ID" --environment-variables KEY=value` (or the console) stores plain text; MUST NOT be used for credentials.
- `secret()` values are SSM Parameter Store SecureString parameters under `/amplify/`; review who can read that path.
