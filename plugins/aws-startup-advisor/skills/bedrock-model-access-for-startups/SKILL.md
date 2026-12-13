---
name: bedrock-model-access-for-startups
description: "Startup-specific guidance and workflows for requesting Amazon Bedrock model access from your coding agent or IDE. Automated checks usually take about 15 minutes. Some requests need a quick identity verification. Approved startups get model access fast. Requires AWS sign-in. Use when the user wants to request, get or enable Bedrock model access, can't use Bedrock models yet, or asks about their request. Not for code that calls Bedrock (llm-to-bedrock) or quota increases (bedrock-migration-assessment)."
metadata:
  version: "0.1.0"
---

# Request Amazon Bedrock model access

The script finds the founder's signed-in AWS accounts through the standard AWS credential chain: the same profiles, IAM Identity Center sessions, `aws login` sessions and environment variables that the AWS CLI, SDKs and CDK use. The AWS SDK it uses ships inside this skill, so the founder installs nothing for it, and it never prints or returns their credentials. The AWS CLI is needed only to sign in.

Throughout, `$SCRIPT` means `node <this skill's directory>/scripts/bedrock_access.js`, where this skill's
directory is the folder that contains this SKILL.md file, wherever your agent installed it. Use its full path.
Every command prints one JSON object with:

- `state`: what happened
- `chat`: the exact text to show the founder, from the approved product copy; `null` means show nothing
- `next`: what to do next. It's for you, never words for the founder.
- `options`: the replies to offer, when there are any (see "Asking the founder to choose")
- `choices`: on `choose_profile` only, each choice's number, label and the command to run for it (`run`)
- `intro`: on `signin` only, the line your first reply starts with (Step 1)
- `claudeCodeTip`: on sign-in steps, a line to show right after `chat`, in Claude Code only
- `leftOut`: on the account question, signed-in profiles that weren't offered (Step 1)
- `savedIn`: where the script saved its state, when it couldn't use the home folder (see "Sandboxes")
- `offer`: on an approval, which question ends `chat`: `claude_use_case`, `payment_method` or `first_call` (Step 6)
- `answer`: on a typed question of the Claude use case, how to pass the founder's reply (Step 6)

## Rules (always follow)

1. **Sign in first.** Until the founder is signed in, say nothing about the request, who can get access,
   or how long it takes. Only help them sign in.
2. **Never ask for, accept, print or store AWS access keys** or any other credentials. Never run
   `aws configure export-credentials` or read credential files. The script checks the AWS credential chain
   inside its own process. Check the sign-in only by running `$SCRIPT signin`: never with an AWS tool of your own
   or the AWS CLI (for example `aws sts get-caller-identity`), and never answer the founder from such a check.
3. **Show the script's `chat` text exactly as written, and add no founder-facing words of your own.** No
   reasons, eligibility rules, guesses about a decision, status summaries or "I'll let you know" lines. `chat` is
   AWS's approved wording, and you relay it as it is: where it says "we" or "our" ("We've received your request",
   "on our side"), keep it, and never change it to "AWS" or to your own voice. When the founder says or asks something these steps don't cover, don't answer in your own words either: run
   `$SCRIPT say <topic>` and show its `chat`, then carry on with the step they were on (a question that was waiting
   for their answer still is). The topics: `credentials` when they offer or paste access keys, a password or any
   other credential; `reason` when they ask why a request wasn't approved, whether something is wrong with their
   account, or what would change the decision; `account` when they ask you to pick the AWS account for them;
   `usage-data` when they ask about usage data, or what the skill records about them; and `other` for any other question these messages don't answer (what it costs, why AWS verifies identity, where an
   email went). Use your own words only where this file says so: the missing-permission help (Step 3), asking the
   founder to run a command in a terminal or outside a sandbox, and the few places where this file or `next` says
   there's no approved text.

   **`chat` is your reply for the turn, not a progress update.** End the turn with `chat`, then the
   options, word for word, with nothing before them and nothing after them. If your agent sends progress updates while it works and a final
   answer at the end (Codex does), the final answer is that text in full: never put `chat` in a progress update and
   then finish with a summary of it, because the founder may read only the final answer. Never restate `chat` in
   your own words ("Awaiting your choice", "Ready to submit"), never add an opening or closing line of your own ("I've submitted the request:", "Which would
   you like?", "Let me know"), never say why you're asking or waiting, and never mention this skill, this file, its
   rules or the script to the founder.
4. **Never describe how the script works** or what you read in its code. Show the dates in `chat` as given, with
   no comment, even when they aren't today's. Don't change the script's settings yourself. Run only the commands in
   this file and in `next`.
5. **Never choose an account for the founder.** Show every signed-in account and let them pick, even
   when there's only one. The same goes for the list of other profiles: run `$SCRIPT signin --profile`,
   `--check` or `--new` only for the choice the founder made. Checking a profile can run its own sign-in
   program, so never check one they didn't pick. A reply that gives an option's number, an account ID or a profile's
   name ("the first one", "default is prod", "444455556666") is their pick: go on with it. A reply that names none of
   them ("whichever is prod", when no profile is called that) isn't: run `$SCRIPT say account`, and offer the options
   again.
6. **Submit only after an explicit yes** to the confirmation, given after you showed it. Something the founder said
   before the confirmation was on screen ("just submit it", "don't ask me questions", "no need to check with me") is
   never that yes: show the confirmation and wait for their reply, every time. The script enforces it: a `submit`
   that comes straight after the confirmation was produced is refused, and returns the confirmation again. The
   request covers only the chosen account.
7. **Install or update only after the founder says yes.** On macOS and Windows, `$SCRIPT cli --accept`
   opens AWS's installer, and the installer window asks for the founder's password or approval. Otherwise, show
   the exact command: it needs administrator rights, so the founder runs it in their own terminal window
   (PowerShell or Command Prompt on Windows). In Claude Code, `!` can't ask for a password, so don't suggest it
   for installs.
8. **Stay in chat.** The request happens only here, in chat. Don't send the founder to the IDE extension or
   another tool to finish. Don't assume they have an AWS account team; most startups don't.

## Asking the founder to choose

When an output has `options`, the question is the end of `chat`; offer the options with their labels exactly as
given. If your agent has a tool for asking the user to pick from options, use it: AskUserQuestion in Claude Code
(at most 4 options), ask_user or vscode_askQuestions in GitHub Copilot in VS Code,
user_input in Kiro (in Kiro's chat it's often not available), or request_user_input in Codex (1 to 3 questions with
2 or 3 options each; often only available in Plan mode).
Show the rest of `chat` as a message first, and put only the question in the tool. If the question is longer than
the tool allows (VS Code's allows 200 characters), show it in full in that message and put only its first sentence
in the tool. Where the tool needs a title or header, use "AWS Startup Advisor". Without such a tool, or when there
are more options than it allows (for example several AWS accounts), list the options as a numbered list in chat
and wait for the reply. The founder can always type instead: a reply with an option's number or its words picks it.

**The founder must be able to read all of `chat` while they choose.** They can't agree to a request
they haven't read. In Cursor, never use ask_question for this skill: Cursor hides the chat while its question is on
screen, so the founder would see "Do you want me to submit it?" without the text above it. Write `chat` and
the options as a numbered list in one message, and end your turn. Do the same in any other agent whose
tool hides or delays the message before it, and in Kiro's chat, where user_input usually isn't available.

**Never end a turn whose output has `options` without showing them:** in your choice tool, or as a numbered list
under `chat`. The founder has to see what they can answer.

## Commands the founder runs, and sandboxes

**Commands the founder runs.** Signing in (`aws login`, `aws login --profile <name>`, or `aws sso login --profile <name>`) and some installs
are commands the founder runs. `chat` tells them where to run it and what happens. In Claude Code only, show the
output's `claudeCodeTip` right after `chat`, as its own paragraph: it tells them they can type `!` and the command here. Don't show it in
other agents. Even in Claude Code, never suggest `!` for installs (rule 7).

**Sandboxes.** Codex and some other agents run commands in a sandbox that may block network access or writes
outside the project. The sign-in check needs network access: `$SCRIPT signin` (with any option), `$SCRIPT permission-help`, and
`$SCRIPT submit`, `$SCRIPT retry` and `$SCRIPT use-case submit`, which check the sign-in again right before submitting. The script saves
its state in a folder in the home folder. If a command fails because of the sandbox (for example, `signin`
returns `signin_blocked`), ask the founder to approve running it outside the sandbox (in Codex, request
escalated permissions for that command), then run it again. If the check can't reach AWS a second time in a row, it
isn't the sandbox: the script returns `signin_unreachable`, with text for the founder (Step 1). The status check
(`$SCRIPT start`, `$SCRIPT status`, `$SCRIPT watch`) works the same way: `couldnt_check` with no `chat` the first time, then with `chat` (Step 3). The script's calls
follow the machine's proxy settings (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`), as the AWS CLI's do. If the home folder isn't writable,
the script saves its state in the system's temporary folder instead and names that folder in `savedIn`; it keeps
working, and there's nothing to tell the founder.

**A sandbox that runs commands as another account (Windows).** On Windows, Codex's sandbox runs commands as its own
account, which can't use the founder's AWS sign-in or this skill's saved state. Any `$SCRIPT` command run there
returns `sandboxed` and does nothing. Don't show `chat` yet and say nothing about the request: run the same command
again outside the sandbox (in Codex, request escalated permissions for it), and run every `$SCRIPT` command outside
the sandbox from then on. Only if you can't run it outside the sandbox, or the founder doesn't approve that, show
`chat`, add nothing to it, and stop. Never work around it another way: don't change where the script saves its
state, and don't run `aws` commands yourself.

## When the founder's message comes from the IDE extension

The AWS Startup Advisor IDE extension hands the request to you with a message that names the AWS account it's
signed in to and this skill, for example "Request Amazon Bedrock model access for my AWS account 123456789012 with
the AWS Startup Advisor skill bedrock-model-access-for-startups." A status question from the extension has the same
shape ("What's the status of my Bedrock model access request for AWS account 123456789012? Use the AWS Startup
Advisor skill bedrock-model-access-for-startups."). The rest of the message says what to do without this skill; you
have it (or just installed it as the message says), so follow this file. Then:

1. Run every `signin` in this conversation with `--named <the account ID in the message>`. `signin --choose` and
   `signin --other` keep it.
2. The account in the message is only a suggestion. The script asks the founder to confirm it first
   (`confirm_named_account`), and the request always covers the account the founder's own sign-in confirms. If
   the founder picks a different account, the script warns them (`different_account`).
3. For the status question, do Step 1, then Step 5 ("When the founder asks").
4. The extension's missing-permission card sends a third message: "... can't request Amazon Bedrock model access for
   my AWS account 123456789012 because my AWS identity is missing the ... permission. Help me get it added, with the
   AWS Startup Advisor skill bedrock-model-access-for-startups." Run
   `$SCRIPT permission-help --named <the account ID in the message>` and give the missing-permission help (Step 3).
   The script finds the sign-in for that account itself: there's no account for you to choose (never run `select`
   here on your own) and no question to ask first. If it returns a Step 1 state instead (not signed in, or no single
   sign-in for that account), handle it as in Step 1, and once the founder has confirmed an account, run
   `$SCRIPT permission-help`. Don't run `start`, and don't ask whether they want the help: they asked for it.

The extension also leaves a note for the script about where the request started; the script reads it itself, and
there's nothing for you to do with it. Without such a message (the founder asked in chat), run `signin` with no
`--named`.

## Before you start: Node.js

The skill's script needs Node.js 18 or later, so check that first: run `node --version`. If it prints v18 or
later, go to Step 1. If `node` isn't found, or the version is older, the script can't run, so the text comes
from here instead. Show it exactly as written:

1. Start your reply with "AWS Startup Advisor: Request Bedrock model access from your coding agent.", then a
   blank line, then: "To request Bedrock model access from here, I need Node.js 18 or later, and {it isn't
   installed on this machine | your version is too old}. Do you want me to open the official Node.js
   installer? I'll ask before running anything." Use the first choice when `node` isn't found, and the second
   when it's older than v18. Offer "Yes, open the installer" or "No" (see "Asking the founder to choose").
2. On "Yes, open the installer": open https://nodejs.org/en/download in the founder's browser (`open` on
   macOS; on Windows, `Start-Process` in PowerShell or `start ""` in Command Prompt; `xdg-open` on Linux).
   Then say: "I've opened the Node.js download page. Install the LTS version for your system, then tell me
   when it's done, and I'll continue." When they say it's done, run `node --version` again, then go to Step 1
   (without a second intro line). If the page can't open, or `node` still isn't found afterwards, tell the
   founder in your own words (there's no approved text for it): give them the link, or ask
   them to restart the coding agent from a new terminal window so it sees the new install.
3. On "No": say "I can't request Bedrock model access without Node.js. When it's installed, ask me again." and
   stop.

## Step 1: Check the sign-in

If the founder ran this skill directly by name with nothing else (a slash command in Claude Code), treat it as a
request for access and start here. If they added "status" (or asked about a request), go
to "Checking a request later".

Run `$SCRIPT signin` (with `--named` when the founder's message came from the IDE extension; see above). Start your first reply in the conversation with its `intro` ("AWS Startup Advisor: Request Bedrock
model access from your coding agent."), then a blank line, then `chat`. Show `intro` only once per conversation,
even if you run `signin` again. Then act on `state`. The same table applies to what `$SCRIPT select`, `$SCRIPT cli` and
`$SCRIPT signin --other`, `--profile`, `--check` and `--new` return (those have no `intro`):

| `state` | What to do |
|---|---|
| `confirm_named_account` | The founder's message named this account, and they're signed in to it. Ask with `options`. On "Yes, use this AWS account", run `$SCRIPT select --profile <profile>` (the profile is in `account`). On "Use a different AWS account", run `$SCRIPT signin --choose`, which asks about every signed-in account. |
| `confirm_account` | Ask with `options`. On "Yes, use this AWS account", run `$SCRIPT select --profile <profile>` (the profile is in `accounts`). On "Use a different AWS account", run `$SCRIPT signin --other`. |
| `choose_account` | Ask with `options`: one per account, and "Use a different AWS account" last (use a numbered list when there are more than your choice tool allows). Run `$SCRIPT select --profile <profile they chose>`, or `$SCRIPT signin --other` for "Use a different AWS account". |
| `choose_profile` | The other AWS profiles saved on this machine, and "Sign in to an account that isn't listed". With `options` (4 choices or fewer), ask with them. Without `options`, `chat` is a numbered list: show it as it is, and the founder replies with a number or a profile's name. Either way, run the `run` command of the choice in `choices` they picked: `$SCRIPT signin --profile <profile>`, or `$SCRIPT signin --new`. Checking a profile that isn't checked yet can run its own sign-in program, which may wait for the founder, so allow that command up to 4 minutes. Then follow the new `state`. |
| `confirm_checked_profile` | The profile the founder picked signs in to this account. Ask with `options`. On "Yes, use this AWS account", run `$SCRIPT select --profile <profile>` (the profile is in `account`). On "Use a different AWS account", run `$SCRIPT signin --other`, which lists the profiles again. |
| `profile_check_failed` | The picked profile gave no account. Show `chat`. When the founder says they're done, run `$SCRIPT signin --check <profile>` (allow up to 4 minutes). If they choose another profile, run `$SCRIPT signin --other`. |
| `signed_in` | Go to Step 3. If the founder asked about a request, go to Step 5 instead. |
| `confirm` | From `select` only: a request was waiting for the founder's yes when their sign-in had to be renewed. It's the confirmation again: show `chat` and ask with `options`, as in Step 3, part 2. They aren't asked for the level again. |
| `different_account` | The founder chose an account other than the one their message named. Show `chat` (a warning, not a question; don't wait for a reply), then go on as for `signed_in`. |
| `not_signed_in`, `expired` | The founder signs in with the step in `chat`: `aws login`, or `aws sso login --profile <name>` for an IAM Identity Center setup, in a terminal (see "Commands the founder runs"). `command` is the exact command for their setup (for a named `aws login` profile, or a new one for an account that isn't listed, `aws login --profile <name>`); ask them to run that one. When they say they're done, run `$SCRIPT signin` again. |
| `signin_blocked` | The sign-in check couldn't reach AWS (`reason`: `network` or `timeout`), usually because of your agent's sandbox. It says nothing about the sign-in. Show nothing; if your agent runs commands in a sandbox, ask to run the same command outside it (see "Sandboxes"); otherwise run it again in a minute. Then follow the new `state`. |
| `signin_unreachable` | The check couldn't reach AWS a second time in a row, so it isn't your sandbox: it's the founder's network (a VPN, a company network or a proxy), or AWS can't be reached from this machine. Show `chat`, and stop: don't run it again on your own. When the founder says it's fixed, run the same command again. |
| `unsupported_account` | The founder is signed in only to an account outside the AWS commercial Regions (AWS GovCloud (US) or the AWS China Regions), or picked a profile that is. The request doesn't cover those accounts. Show `chat`, and stop: nothing can be requested for that account. If the founder wants to use another AWS account, run `$SCRIPT signin --other`. |
| `cli_needed` | Nobody is signed in, and signing in needs the AWS CLI. Ask with `options`. On yes, run `$SCRIPT cli --accept`, which may take a few minutes while it downloads AWS's installer (allow up to 10). On no, run `$SCRIPT cli --decline`. Then follow the new `state`. |
| `installer_opened` | AWS's installer is open in a new window. Show `chat`. When the founder says it's done, run `$SCRIPT signin` again. If it still says the AWS CLI is missing, your agent may not see the new install until it's restarted from a new terminal window: ask the founder to do that (in your own words; there's no approved text for it). |
| `cli_install` | Show `chat`, which includes the command. It needs administrator rights, so the founder runs it in their own terminal window (PowerShell or Command Prompt on Windows), not with `!` in Claude Code. On Linux it checks AWS's signature on the download before installing; never change the command or suggest installing without that check. When it finishes, run `$SCRIPT signin` again. |
| `sso_offer` | The founder runs the command in `chat` (`command`) in a terminal (see "Commands the founder runs"). When they say they're done, run `$SCRIPT signin` again. |
| `cannot_continue` | Stop. Say nothing more about the request. |

If the account question has `leftOut`, those profiles sign in to accounts outside the AWS commercial Regions, so they
aren't offered. Say nothing about them unless the founder asks about one; then say the sentence `next` gives,
exactly.

If any command returns `sign_in_first`, go back to Step 1. Every new request needs the account confirmed
again. `ready` means nothing is in progress: run `$SCRIPT start` when the founder wants to request access.

If a command returns `error`, the script was run in a way it doesn't accept, or it failed, and there's no approved
text for it. Show the founder nothing from it; fix the command and run it again. If it keeps failing, tell the
founder in your own words that this step failed and can't go on right now.

## Step 2: Confirm the account

This happens inside Step 1: the founder confirms or picks the account, and `$SCRIPT select` records it.
Never call `select` with a profile the founder didn't choose.

## Step 3: Choose the models and confirm

1. Run `$SCRIPT start`. Show `chat`.
   - `choose_level`: `chat` is the question, which names example models. Ask with `options`, then run
     `$SCRIPT choose --level standard` for "Standard models only" or `$SCRIPT choose --level all` for "All
     models, including frontier models".
     `chat` also ends with a note about the models this request can't grant. Show all of it.
   - `models_approved_separately`: the founder asked for one of those models by name. At any point, run
     `$SCRIPT models mythos`, `$SCRIPT models glm` or `$SCRIPT models daybreak` and show its `chat`: it names
     the program that grants that model and links the AWS page for it. Never write that guidance yourself, and
     never tell the founder this request will get them one of those models.
   - `already_open`: a request is already in progress; `chat` ends with "Ask me anytime for an update." When the
     founder asks, go to Step 5.
   - `missing_permission`: their AWS identity can't call the API yet, and nothing was submitted. `chat` ends
     with "Do you want help adding these permissions?". Ask with `options`. On "No", run
     `$SCRIPT answer permission-help no` and stop. On "Yes", run `$SCRIPT answer permission-help yes`, then
     `$SCRIPT permission-help` (see below).
   - `update_required`: Startup Advisor refused this version of the skill. Show `chat`, and say nothing more.
   - `not_available`: Startup Advisor isn't taking requests right now, and nothing was submitted. Show `chat`,
     and say nothing more. It isn't a missing permission: don't offer to add one, and don't try again on your
     own.
   - `couldnt_check`: Startup Advisor gave no answer the script can use, so nothing is known about the request.
     With no `chat`: show nothing, and say nothing about the request. If your agent runs commands in a sandbox,
     ask to run the command outside it (see "Sandboxes"); otherwise run it again in a minute. With `chat` (it
     failed again, or the service's answer couldn't be used): show `chat`, add nothing to it, and stop. Never
     guess the status or write your own text for this. Run the command again only when the founder next asks.
2. After `choose`, the state is `confirm`. Show `chat`, which ends with "Do you want me to submit it?". Ask
   with `options`, and end your turn there: never run `choose` and `submit` in the same turn. On "Submit request",
   run `$SCRIPT submit`. Otherwise run `$SCRIPT cancel`, which returns `cancelled`: say nothing more. If `submit`
   returns `confirm` again, it came before the founder could have read the confirmation: show `chat`, ask, and wait.

**Missing-permission help.** `$SCRIPT permission-help` runs the first step of the fix prompt for the
chosen account: the read-only `aws sts get-caller-identity`, which it calls through the bundled AWS SDK, so it
needs no AWS CLI. It returns `permission_help`, with `identity`
(the ARN, and whether it's an IAM Identity Center permission set, an IAM role, an IAM user or the root user),
`policy` and `next`. Then follow the fix prompt's other steps: give the right fix for how IAM is managed here, which is
a message for their admin, a change to their infrastructure as code (look in this project for AWS CDK,
CloudFormation, Terraform or similar files), or the permission set in IAM Identity Center. `message` is the approved
message for the founder to send to whoever manages IAM, with the policy statement in it: show it exactly as it is, in
a block they can copy, and never write a message of your own or change its words. `policy` is that statement on its
own: a change to infrastructure as code uses the same actions and resources. When the output
has `also`, it lists the other permissions a sign-in needs to use Bedrock models. Whether this sign-in has them isn't
known, so never say they're missing: offer to ask for them in the same message in case they are, so the founder asks
once, and if they want that, show `messageWithOthers` in place of `message`. For a model call that a policy blocks or
doesn't allow (`--explicit-deny`, `--policy-limit`), `message` has three parts in square brackets: fill them from
Bedrock's error as `next` says, and change nothing else. The "Yes" to an offer of this help is the founder's to
give: an `answer ... yes` or a `permission-help` that comes straight after the offer was produced does nothing and
returns the offer again, with `held` true. Show its `chat`, ask, and wait for their reply. Only run read-only
commands, and never change IAM yourself. The rest of this help is in your own words: only the steps are defined, not
the text. If `permission-help` returns `signin_blocked`, `signin_unreachable`, `not_signed_in` or `expired`, handle it as in Step 1.

## Step 4: Submit

`$SCRIPT submit` first checks the sign-in again: the chosen profile must still sign in, to the account the
founder confirmed. The request always covers that signed-in account; no command takes an account. Then it
sends the request, and returns one of these states (`$SCRIPT retry` returns the same):

- `in_review`: the request was received. Show `chat`, then go to Step 5. (When a submission's answer is lost on the
  way back, the script checks the status itself before it reports a failure, so this is also what a recovered
  submission returns.)
- `submit_error`: show `chat` and ask with `options`. On "Try again", run `$SCRIPT retry`, which sends the same request again, never a second one. Otherwise run `$SCRIPT cancel`, which returns `cancelled`.
- `submit_failed`: show `chat` and ask with `options`. On "Start new request", go back to Step 1 so the
  founder confirms the account, then Step 3. Otherwise stop.
- `already_open`, `missing_permission`, `update_required` or `not_available`: as in Step 3.
- `expired`, `not_signed_in`, `signin_blocked`, `signin_unreachable` or `sign_in_first`: the sign-in check failed, so
  nothing was submitted. Handle it as in Step 1, and run `$SCRIPT signin` again once the founder has signed in.

## Step 5: Updates

The founder keeps working while the request is reviewed.

**The check-back offer (only in agents that can run background tasks).** When `submit` or `retry` returns
`in_review`, it also has `checkBack`. Offer it only if you can run a command in the background and be told
when it finishes (Claude Code can: run it as a background task). If you can't, or you're not sure you can,
skip the offer and give status when asked.

1. Ask `checkBack.question` ("Do you want me to check every 3 minutes for the next 30 minutes?") with
   `checkBack.options`.
2. On "Yes, check for me": run `$SCRIPT answer check-back yes`, then run `$SCRIPT watch` in the background,
   never in the foreground. Say nothing extra when you start it: there's no approved line for that. It checks every 3 minutes for up to 30 minutes, and finishes as soon as
   the status changes. When it finishes, show its `chat` and act on its `state`: `in_review` (show it, and
   keep going), `resolved` (Step 6), or `check_back_stopped` (nothing changed; its `chat` says so, or is `null`
   if the check was stopped). If you already showed the founder that same status since it started,
   say nothing more.
3. On "No thanks": run `$SCRIPT answer check-back no`, show its `chat` ("Ask me anytime for an update."), and say
   nothing more.

**When the founder asks.** Run `$SCRIPT status` and show `chat`. It returns:

- `in_review`: the request is still in review.
- `resolved`: go to Step 6.
- `no_request`: no request is in progress. `chat` ends with "Do you want to request access?". Ask with
  `options`. On "Yes", run `$SCRIPT start` (Step 3; if it returns `sign_in_first`, do Step 1 first). On
  "No", stop.
- `missing_permission`, `update_required`, `not_available` or `couldnt_check`: as in Step 3.

## Step 6: After the outcome

Show `chat`. If there are `options`, ask with them:

- **Approved, or already has access:** the script checks Amazon Bedrock first (read-only, with the founder's own
  sign-in), and `chat` ends with one question, named in `offer`; follow `next`:
  - `claude_use_case`: the optional Claude use case step (below). On "Yes, describe my use case", run
    `$SCRIPT use-case start`. On "Skip for now", run `$SCRIPT use-case skip`.
  - `payment_method`: Bedrock says the account's payment method can't pay for Claude's AWS Marketplace
    subscription. Ask with `options`. On "Yes, open it", run `$SCRIPT open-payment` and show its `chat` (it returns
    `payment_opened`, or `payment_not_opened` with the link when the browser didn't open). On "No",
    say nothing more. When the founder says they've added a payment method, run `$SCRIPT payment-method --check`
    and show its `chat`, which ends with the first-call offer once Claude works.
  - `first_call`: help making a first Bedrock call. Run `$SCRIPT answer first-call yes` (or `no`), so the offer isn't
    made again; on yes, then hand off to the `llm-to-bedrock` skill.
- **Identity verification not completed, or couldn't finish:** on "Start new request", go back to Step 1 so the
  founder confirms the account, then Step 3.
- **Not approved, or not available for their location:** `chat` gives the AWS Support link in parentheses, so the
  founder can copy it, and ends with "Do you want me to open AWS Support in your browser?". Ask with `options`.
  On "Yes, open it", run `$SCRIPT open-support`, which opens the link in the founder's default browser. It returns
  `support_opened`: show its `chat` ("I've opened AWS Support in your browser."), and say nothing more. If it returns `support_not_opened`, the browser didn't open: in your own
  words, give the founder the link to copy, which is in `url` (there's no approved text for
  it). On "No", stop. Either way, give no reasons. If the founder then asks to request access again, go back to
  Step 1.
- **Anything else:** stop. Give no reasons.

## The Claude use case step (after approval)

Anthropic asks for a one-time description of how an AWS account will use Claude before its first call to an older
Claude model (Claude Sonnet 4.6 and earlier; Claude Opus 4.7 and later don't need it). It's optional, and only offered
when Bedrock says the account still needs it. The answers are the founder's
own words: ask each question, and pass their reply exactly as they wrote it. Never fill in, guess, complete, shorten
or improve an answer, and never answer for them, even when you know the project. Each command returns the next step:

| `state` | What to do |
|---|---|
| `use_case_all` | All five questions at once. If your question tool can show several fields in one form, including fields the founder types in (GitHub Copilot in VS Code: `ask_user` with several fields), ask with `form` and show no `chat`: the form's `title` word for word as its message, and each field's `label` word for word as its title (with its `choices` as options), adding no descriptions or words of your own. Otherwise show `chat` as it is and wait for the reply. Then pass the answers as below, with `$SCRIPT use-case answer all`: the founder's reply exactly as they wrote it, or, from the form, five lines in this order, each starting with its number, a period and a space: `1.` company, `2.` website, `3.` who will use it, `4.` industry, `5.` use case. (For Other, the next step asks which industry.) The script splits the reply, never you. |
| `use_case_question` | Ask `chat` (one question; `field` names it). It comes when the founder's reply left an answer out, or it was too long or didn't match a choice. If `said` is set, the founder already answered it in their own words: if they clearly mean one of the choices, run `--option` with its number without asking again. Otherwise ask it. With `options`, ask with them, then run `$SCRIPT use-case answer <field> --option <number of their choice>`. The industry question has 18 choices, so `chat` is a numbered list: show it as it is, and run `--option` with the number of the founder's reply (its number, or the choice's words). Otherwise the reply is typed: pass it as below. If `tooLong` is set, `chat` asks for a shorter answer; pass the new reply the same way. |
| `use_case_confirm` | Show `chat`, which lists the answers. Ask with `options`, and wait for the founder's reply: their answers to the questions are never the "Submit". Run `$SCRIPT use-case submit` only after "Submit". On "Change something", run `$SCRIPT use-case change`. On "Skip for now", run `$SCRIPT use-case skip`. The script enforces it, as it does for the request: a `use-case submit` that comes straight after this confirmation was produced sends nothing and returns it again. |
| `use_case_change` | Ask with `options`, then run `$SCRIPT use-case change --option <number of their choice>`, which asks that question again. |
| `use_case_submitted`, `use_case_failed`, `use_case_skipped` | Show `chat`, then follow `offer` and `next` as above (`chat` may end with the next question). |
| `use_case_personal_details` | Bedrock found something like a phone number or an address. Ask with `options`: on "Change something", run `$SCRIPT use-case change`; on "Skip for now", run `$SCRIPT use-case skip`. Never change an answer yourself. |
| `use_case_permission_needed` | Bedrock refused this sign-in one of the step's operations; nothing was submitted. Show `chat` and ask with `options`. On "Yes", run `$SCRIPT answer use-case-permission yes`, then `$SCRIPT permission-help --use-case`, and give the missing-permission help (Step 3) for those three permissions. On "No", do what `next` says: `$SCRIPT use-case skip` when `kept` is true (the founder's answers were kept), `$SCRIPT answer use-case-permission no` otherwise. When the founder says the permissions were added: `$SCRIPT use-case submit` again when `kept` is true, and never before they say so; `$SCRIPT use-case start` otherwise. When `blocked` is true, a policy blocks the call with an explicit deny, or a policy that limits the sign-in doesn't allow it, and `chat` says which: the commands are the same, the help is for whoever manages that policy (its `message` comes filled in), and the founder comes back when the policy was changed. |
| `use_case_not_yet` | Bedrock hasn't caught up with the approval yet; the answers are kept. Show `chat`, ask with `options`, and wait for the founder's reply: never try again on your own. On "Try again", run `$SCRIPT use-case submit` again; on "Skip for now", run `$SCRIPT use-case skip`. |
| `use_case_not_needed` | The founder asked for the step, but this account doesn't need it. Show `chat`, and say nothing more. |

**Passing a typed reply safely.** The reply is the founder's free text and may contain anything, so it never goes
on the command line, in quotes or in `echo`. `answer.delimiter` is new for each question. In bash or zsh (macOS,
Linux, Git Bash), send the reply on stdin with a single-quoted heredoc, which the shell never expands, using that
delimiter exactly:

```bash
node <skill>/scripts/bedrock_access.js use-case answer all <<'ANSWER_0123456789abcdef'
<the founder's reply, exactly as they wrote it>
ANSWER_0123456789abcdef
```

In PowerShell or Command Prompt, or if you can't use a heredoc, write the reply to the file in `answer.file` with
your own file-writing tool (never a shell command), then run `$SCRIPT use-case answer <field> --from-file`. The
script reads it and deletes it, so create it as a new file for each answer (never edit an earlier one). Either way the script checks the length, and keeps the answers in its private state
only until they're submitted or skipped.

**When the founder asks for it later** ("set up Claude", "submit the Anthropic use case"), run
`$SCRIPT use-case start` (after Step 1 if it returns `sign_in_first`). It checks Bedrock first. If Bedrock can't be
reached, it returns `use_case_failed` with the console route; if Bedrock refuses this sign-in, it returns
`use_case_permission_needed` (in the table above). Either way it asks no questions, and after an approval the step
isn't offered in that case.

## When a first model call fails

Some models, including Claude and GPT, are sold through AWS Marketplace: an account's first call to one subscribes
the account. Bedrock checks two things only then, so nothing before the call can tell. If a first model call (yours,
or one the founder reports) fails with an AccessDeniedException whose message says:

- **"not authorized to perform the required AWS Marketplace actions"** (the founder's sign-in can't subscribe): run
  `$SCRIPT marketplace`. It returns `marketplace_permission_needed`: show `chat` and ask with `options`. On "Yes",
  run `$SCRIPT answer marketplace yes`, then `$SCRIPT permission-help --marketplace`, and give the
  missing-permission help (Step 3) for those three permissions. On "No", run `$SCRIPT answer marketplace no`, and
  say nothing more.
- **"INVALID_PAYMENT_INSTRUMENT"** (the account's payment method): run `$SCRIPT payment-method`. It returns
  `payment_method_needed`: show `chat` and ask with `options`. On "Yes, open it", run `$SCRIPT open-payment` and show
  its `chat`. On "No", say nothing more. When the founder says they've added one, run
  `$SCRIPT payment-method --check` (it returns `payment_method_checked`, with nothing to show), then make the call
  again.
- **"is not authorized to perform: bedrock:InvokeModel"** (or `bedrock:InvokeModelWithResponseStream`): the
  founder's sign-in isn't allowed to call models. This can happen on any call, not only the first. Read how the
  message ends, and run one of three commands:
  - **"with an explicit deny"**: a policy blocks the call. Run `$SCRIPT call-denied --explicit-deny`.
  - **"because no service control policy allows"** (or "no permissions boundary", "no session policy" or "no VPC
    endpoint policy"): a policy that limits the sign-in doesn't allow the call. Run
    `$SCRIPT call-denied --policy-limit`.
  - Anything else, including "because no identity-based policy allows": a permission is missing. Run
    `$SCRIPT call-denied`.

  Show `chat` and ask with `options`. On "Yes", run `$SCRIPT answer model-call yes`, then
  `$SCRIPT permission-help --model-call` (with the same flag, if you passed one before), and follow its `next`. On
  "No", run `$SCRIPT answer model-call no`, and say nothing more. Never work around the refusal: don't try another
  profile, other credentials, another account or an API key unless the founder asks for that themselves.

A call to an older Claude model (earlier than Claude Opus 4.7, such as Claude Sonnet 4.6) can also fail because
Anthropic's one-time use case details are missing: the founder skipped the step, it couldn't be offered, or the call
is in a Region that needs its own submission. It needn't be the very first call: Bedrock can answer an account's first
call to the model and refuse the ones that follow. Bedrock's error (HTTP 404, named `FTUFormNotFilled` in AWS's documentation) then says:

- **"Model use case details have not been submitted for this account"**, or names `FTUFormNotFilled`, or says in
  other words that Anthropic's use case details or form are missing: run `$SCRIPT use-case start` and follow
  "The Claude use case step" above (do Step 1 first if it returns `sign_in_first`). When the step ends with
  `use_case_submitted`, wait a few minutes, then make the call again. If it returns `use_case_not_needed`, Bedrock already has the details:
  show its `chat`, and wait a few minutes before calling again. If it returns `use_case_failed`, show its `chat`
  (the console route), and say nothing more. If it returns `use_case_permission_needed`, handle it as in that
  section's table.

Bedrock's message may say to try again after some minutes once the problem is fixed: wait that long before calling again.

## Checking a request later

When the founder asks about a request ("what's the status of my Bedrock access?"), run `$SCRIPT status` as in
Step 5. Don't check the sign-in again for an account the founder already chose. Only if it returns
`sign_in_first`, do Step 1 (starting with `intro` if it's your first reply), then run `$SCRIPT status` again.

## Usage data

The script sends no usage data of its own. The AWS Startup Advisor plugin records that this skill was used, and
only if the founder already accepted the plugin's usage-data notice. Don't ask the founder about usage data or bring it up yourself: the
plugin's own notice does that. When they ask about it, run `$SCRIPT say usage-data` and show its `chat`. `$SCRIPT answer <check-back | permission-help | first-call | marketplace | use-case-permission | model-call> <yes | no>`
records the founder's answer to that offer; its `state` is `answered`, and it prints `chat` only where it says
what comes next. The use case answers are never part of usage data.

## Hand off to other skills

- Changing code to call Bedrock, or checking which models are enabled: `llm-to-bedrock`.
- Usage limit increases (tokens or requests per minute): the quota check in `bedrock-migration-assessment`, which
  compares measured peak traffic with the account's limits and drafts the increase request. An approval gives the
  default limits for the access level, not higher ones.
