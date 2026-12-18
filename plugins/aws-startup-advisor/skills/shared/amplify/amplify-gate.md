# AWS Amplify gate (canonical)

> Canonical source, vendored into `start-building-for-startups` and `architect-for-startups`
> (`references/vendored/amplify/amplify-gate.md`) and kept byte-identical by `tools/sync-vendored.py`.
> Edit this file, then sync. Each skill decides **when** to run the gate; this file owns **what** it checks
> and says.

AWS Amplify builds and hosts web apps on AWS, and adds a managed Postgres database, sign-in, and a data API
when the app needs them. The `aws-amplify` skill (in the `aws-core` plugin) runs every Amplify command. This
plugin decides **who** Amplify fits, says **why**, and hands off. It never writes `amplify.jsonc` or runs the
Amplify CLI itself.

## Skip the gate: hand off straight away

Hand off to `aws-amplify` with no questions when any of these is true:

- The user asks for Amplify by name.
- The repo is a Gen 3 project (`amplify.jsonc`) or a Gen 2 project (`amplify/backend.ts`,
  `@aws-amplify/backend` in `package.json`, `amplify_outputs.json`, or `amplify.yml` with no Gen 1 marker
  below).

These two cases do not skip the gate:

- **Only an Amplify library** (`aws-amplify`, `@aws-amplify/ui-react`, or another `@aws-amplify/*` package
  with none of the markers above): treat it as a hint, and run the gate from check 1.
- **A Gen 1 project** (`amplify/.config/` or `aws-exports.js`), even with an `amplify.yml` build spec:
  `aws-amplify` does not cover Gen 1. Do not hand off and do not recommend Amplify; continue the skill's
  normal flow.

If `aws-amplify` already took this request earlier in the conversation, do not run the gate or argue against
it. Pick up at "After the deploy" once the deploy has finished.

## The gate

Recommend Amplify only when all three checks pass. If any check fails, continue the skill's normal flow
without mentioning Amplify or this gate, not even to say it doesn't fit. Bring up Amplify only if the user
asks about it.

**1. It is a web app.** Pass on a website or web app, static or server-rendered, with or without a database
and sign-in. Signals: Next.js, Nuxt, Astro, SvelteKit, Remix, Vue, Angular, React with Vite, plain HTML,
or an empty folder for a new web app. When the repo and the conversation do not answer it, ask one picker:

> What kind of app are you building or deploying?
>
> 1. A website or web app, with or without a database and sign-in
> 2. An API or backend service
> 3. An AI agent
> 4. Something else, like a mobile app, data pipeline, or ML model

Only option 1 continues the gate. Option 3 goes to `agent-advisor`. Options 2 and 4 continue the normal
flow.

**2. Nothing rules it out.** Any one of these, seen in the repo or the conversation, fails the gate. Do not
ask about each one: the recommendation below names the main ones, so the founder can rule them out.

- Terraform, AWS CDK, or AWS CloudFormation in the repo that creates more than static hosting (for example a
  database, functions, queues, an API, or a VPC). IaC that only hosts a static site (S3, CloudFront, a deploy
  pipeline for them) does not fail this check; see "Existing hosting-only IaC" below. Hosting-only means:
  S3 buckets, CloudFront (with origin access control or CloudFront Functions), Route 53 records, ACM
  certificates, the IaC's own state backend, and an IAM role that only deploys the site. Anything else,
  including Lambda@Edge, counts as more than hosting. If unsure, treat it as more than hosting.
- A Dockerfile or other container setup, or a request for containers
- A backend service that is not JavaScript or TypeScript (Python, Go, Java, Ruby, .NET)
- Long-running workers, queues, or scheduled jobs outside the web app (for example appointment reminders
  sent on a schedule)
- GPU, model training, or self-hosted model serving
- A need for DynamoDB, AppSync, or realtime GraphQL
- SOC 2, HIPAA, PCI DSS, or FedRAMP requirements
- A required AWS Region outside: us-east-1, us-east-2, us-west-2, eu-west-1, eu-west-2, eu-north-1,
  ap-south-1, ap-southeast-2, ap-northeast-1
- Another host named for this app (Vercel, Netlify, Cloudflare, Render, Firebase)
- An app built in Lovable, Bolt, or Replit (the `launch-with-aws` skill covers those)
- WordPress or another server-installed CMS (Amazon Lightsail fits better)
- A Gen 1 Amplify project (`amplify/.config/` or `aws-exports.js`)

**3. The user is new to AWS.** Pass when the conversation says so ("first time on AWS", "never used AWS"),
when an AWS experience rating is 1 or 2 out of 5, or when the team is non-technical. Otherwise ask one
picker:

> How familiar are you with AWS?
>
> 1. New to AWS
> 2. I've used a few AWS services
> 3. I run infrastructure on AWS today

Only option 1 passes.

## Recommend (gate passed)

Two or three plain sentences, then a picker. Adapt this example to the app:

> AWS Amplify fits this app. It builds and hosts your Next.js app on AWS, and adds a Postgres database and
> sign-in when you need them. You start free on the Basic plan, and you won't write IAM policies or
> Terraform. This assumes the app's server code is JavaScript or TypeScript, with no scheduled jobs or
> background workers (like reminder emails), no HIPAA, PCI DSS, or SOC 2 needs, and that it can run in US
> East, US West (Oregon), Europe (Ireland, London, Stockholm), or Asia Pacific (Mumbai, Sydney, Tokyo).
>
> 1. Deploy with AWS Amplify (recommended)
> 2. One of those doesn't fit my app
> 3. Show me other AWS options

Options 2 and 3 continue the skill's normal flow, with no further Amplify pitch. Hand off only after the
founder picks option 1. In `start-building-for-startups` only, for a request to build an app rather than
deploy one, option 1 reads "Build it with AWS Amplify (recommended)"; `architect-for-startups` keeps "Deploy
with AWS Amplify". A build hand-off passes along what the founder has described (what the app does, who uses
it, sign-in and data needs); `aws-amplify` builds the app from there, so this skill's discovery stops. Any
hand-off also says when hosting-only IaC already serves the site, and that retiring it or moving a domain
are separate steps that need the founder's yes.

**Existing hosting-only IaC.** When the repo's Terraform, CDK, or CloudFormation only hosts a static site, add
one sentence that names it and says Amplify would host the site instead, for example: "Your repo already has
CDK code that hosts the site on S3 and CloudFront. Amplify would host it instead; retiring the old stack is a
separate step, and I'd confirm with you before touching it." Never suggest deleting or destroying existing
infrastructure. Replace option 3 (do not add a fourth option) with "Keep using my existing CDK" (or Terraform, or CloudFormation), which continues the
normal flow with that IaC.

State only what this file says about Amplify. In particular, git deploys work from GitHub (github.com) and
GitLab (gitlab.com) only, not Bitbucket or other git hosts; without one, the app deploys from the founder's
machine.

## Hand off

- **`aws-amplify` is in the available skills list:** load it and let it run the deploy. It deploys to a
  preview URL first and asks before production.
- **It is not:** give the user both ways to get it, then stop. Do not improvise Amplify commands.
  - Ask your agent: "Set up Amplify for me using
    https://docs.aws.amazon.com/amplify/latest/userguide/deploy-with-ai-agents.md and deploy my app."
  - Or install the skill and restart the agent: `aws agent-toolkit add-skill --skill-name aws-amplify`

## Journey

The first journey summary comes before the gate runs, so its Deploy step names only
`start-building-for-startups`. Name `aws-amplify` in a later journey message only after the gate passed or
the founder chose Amplify, and only if `aws-amplify` is in the available skills list.

## After the deploy

Pick back up for the startup topics only:

- **Cost:** the Basic plan is $0 and pauses a resource when it reaches its monthly allowance. Pro ($20/month)
  and Pro Plus ($45/month) have overages off by default, with an optional cap. Still set up AWS Budgets.
  Check current prices at https://aws.amazon.com/amplify/pricing/.
- **Credits:** Amplify charges appear on the AWS bill. Do not promise that AWS Activate credits cover them;
  tell the founder to check their credit terms, and point to `knowledge-base-for-startups` for Activate.
- **What to add next:** Amazon S3 and Amazon Bedrock connect to the app through Amplify integrations.
- **When to outgrow it:** containers, long-running workers, DynamoDB, multi-account, or compliance needs.
  At that point, return to this skill's normal recommendations.
