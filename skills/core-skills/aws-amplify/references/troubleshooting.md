# Troubleshooting Amplify Gen 3 Deployments

The defaults agents most often get wrong, which file holds the fix for each symptom, what to do when the CLI is missing or the access log is empty, and how to report an issue the user's code does not cause.

## Easy to Get Wrong

Defaults and names that agents most often get wrong. Check these first when a command did something other than expected.

- Without `-e`, `deployment list` covers every environment, `access-control get`/`edit` the identity provider, most others `preview`.
- `app edit --git`/`--git-branch` point production at that branch, preview at every other; `env edit --git-branch` sets one environment and **replaces** its set.
- Gen 3 never creates an integration's resource.
- Next.js output is `.amplify`, not `.next` (`out` for a static export, `output: 'export'`).
- `--app` names the app; `--name` names it only on `create`.
- Agents/CI: pass `--timeout 10m` to `logs get --follow` and to every `--watch` (access control, network, `domain verify`); without it they stop early, and `--watch` then exits 10 while the change is still in progress, so poll `get`, not `enable` ([logs.md](logs.md), [agent-workflows.md](agent-workflows.md)). `deploy` has no `--timeout`.
- `deploy` adds the `backend` if the app has none; a git deploy doesn't. No Docker (`container_runtime_not_found`): don't install it; offer the cloud `preview` backend.

## Find the Fix by Symptom

| Symptom | File: its sections |
|---|---|
| A build that fails; a deploy that succeeds but serves a blank page, a file that 404s on some pages, or a single-page app's deep link that 404s | [troubleshooting-build.md](troubleshooting-build.md): Build Failures; Blank Page After a Successful Deploy; Images or Files 404 on Some Pages Only; Deep Links Return 404 |
| 500s or the app's own error page, a request cut off at a time limit, a blocked request or a 403 page, the platform's limits | [troubleshooting-runtime.md](troubleshooting-runtime.md): Runtime Errors; Blocked Requests and 403 Pages; Timeout Issues; Deployment Limits |
| A deployment stuck in progress or cancelled; pushes or PRs that deploy nothing; one commit built twice; an environment URL that serves another branch; production using preview's resources | [troubleshooting-deploy-state.md](troubleshooting-deploy-state.md): Deployment State Issues; Preview Not Deploying; Same Commit Built Twice; Environment URL Serves Another Branch; Production Using Wrong Resources |
| An error message from a command (credentials, app names, deployment ids, quotas, roles) or from `integration connect` | [troubleshooting-errors.md](troubleshooting-errors.md): Common Error Messages; Integration Connect Errors |
| An error from connecting a repository or setting an environment's tracked branches and deploy triggers | [troubleshooting-git.md](troubleshooting-git.md) |
| A deployed backend (Postgres, sign-in, Data API) | `backend-troubleshooting-<name>.md`: [backend-overview.md](backend-overview.md) names each |

## CLI Not Available

### Symptoms

- `aws amplifygen3` or one of its subcommands returns "invalid choice", or `aws` returns "command not found"
- `aws amplifygen3` prints "command not found; remove [toplevel] ... from ~/.aws/cli/alias": an alias the preview CLI added is left in `~/.aws/cli/alias`. With the user's go-ahead, remove the `amplifygen3` line the message names, then run the command again (if it still fails, the fix below applies)

### Fix

`aws amplifygen3` is part of the AWS CLI v2. "invalid choice" means the installed AWS CLI is older than the command: update the AWS CLI to the latest version (https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), check it with `aws --version`, and run the command again. If `aws` itself is not found, install the AWS CLI v2 from the same page. The Linux and macOS installers need `sudo`: ask the user before running one, or give them the commands. `aws-cli/1.` in `aws --version` is version 1, which an update keeps: install version 2. If the version does not change after an update, another `aws` comes first on the `PATH` (`which -a aws`).

If a command fails on an unrecognized flag, check `aws amplifygen3 <subcommand> help` (`aws amplifygen3 help` lists the commands). Help reflects the installed CLI version, so a flag this skill documents can be missing from an older install; see [command-output.md](command-output.md) "Using CLI Help".

## Access Logs Missing

`--log-type access` finds nothing on `preview` because delivery is off there by default (`logs get` says `Their delivery to CloudWatch is off` and names the flag that turns it on), and `production` is sampled at 5%: `logs get` then prints `Note: Access logs are sampled at 5% — results may not reflect all traffic.`, and about 60 requests give about a 95% chance of one kept line. Enable or raise the rate with `aws amplifygen3 env edit --access-log-cwl-sampling-rate 100 --env preview`; only traffic served after the change is captured. If `aws amplifygen3 logs-config get --env <env>` already shows a rate and new traffic still logs nothing, don't enable it again: report it ([Reporting Issues](#reporting-issues)). See [logs.md](logs.md) "Sampling Notices", and [logs-config.md](logs-config.md) for every rate.

## Reporting Issues

When an issue is not caused by the user's code, offer to report it after a reasonable recovery attempt (retry once for a transient error, check this skill for misuse), as a GitHub issue in the repository that ships the part with the bug. Do not block the user's work on it.

- **The `aws amplifygen3` commands and the service:** [aws/aws-cli](https://github.com/aws/aws-cli). Follow its [AGENTS.md](https://github.com/aws/aws-cli/blob/v2/AGENTS.md), "Issues and PRs", and use the Bug Report template; start the title with the command.
- **The client SDK and the framework adapters (`@aws-amplifygen3/*`):** [aws-amplifygen3/amplifygen3](https://github.com/aws-amplifygen3/amplifygen3). Follow its [AGENTS.md](https://github.com/aws-amplifygen3/amplifygen3/blob/main/AGENTS.md).
- **This skill:** [aws/agent-toolkit-for-aws](https://github.com/aws/agent-toolkit-for-aws). Follow its [SUPPORT.md](https://github.com/aws/agent-toolkit-for-aws/blob/main/SUPPORT.md) and its [bug report form](https://github.com/aws/agent-toolkit-for-aws/issues/new?template=bug_report.yml); the title is "aws-core: (short issue description)", `aws-core` being the plugin that ships this skill.
- **A failure that needs the account's ARNs or resources to investigate:** AWS Support (a technical support case), never a public issue. The free Basic support plan can't open one; without a paid plan, the issue built from a new sample is the report, with the Region and the time but no IDs.
- **A security issue:** never a public issue. Use [AWS vulnerability reporting](https://aws.amazon.com/security/vulnerability-reporting/).

**Ask the user before you draft any report.** An issue is public, and it is filed under the user's own GitHub name. The user asking for a report is that yes; a request to fix the problem is not.

**Never put the user's code, logs or command output in an issue.** Their code may not be cleared for release, and their logs carry their app's names, URLs and data. Write a new, minimal sample instead: a new project with generic names and only the code the failure needs. Reproduce the failure with it, locally when it shows there, and give that sample's commands and output in the issue. A reproduction in the cloud creates an app in the user's account: get the user's go-ahead first, and their yes before you delete it afterwards. If you can't run the sample here, give its steps and leave the output for the user to add after they run it. A failure the sample does not reproduce needs the user's own resources to investigate: that is a support case (above), not an issue.

Search the repository's open issues first, and add to a matching one instead of opening another. Draft the issue with the form's fields: what the sample does, its command and error, the expected and the current behaviour, the steps to reproduce with the sample, `aws --version` (or the package's version) and the environment (operating system, Node.js version). Leave out account IDs, ARNs, keys, tokens and personal data. Show the draft to the user: the user reviews it and files it, never the agent alone. A draft for aws/aws-cli ends with "generated by AI tools, and reviewed by", for the user to finish with their own GitHub handle.

Report:

- A CLI command failing with an unexpected error, or a previously working command failing
- An error the CLI output does not explain, or repeated failures on a step done as documented
- Output that differs from what this skill describes, or instructions that were unclear or wrong
- Something the user needed that Amplify Gen 3 does not support, or that needed the console: a feature request (aws/aws-cli's `feature-request` template), not a bug
- A backend command failing unexpectedly: `local run` won't start, a `local` error the backend references don't describe, a deployed backend that never reaches `READY`, or `deploy` failing for an app with a backend

Do not report:

- Routine successful deployments
- Build errors from the user's own code (TypeScript errors, missing dependencies)
- Expired credentials (`AWS credentials are invalid or expired.`, `AWS SSO session is expired or invalid.`; exit 253): tell the user instead
