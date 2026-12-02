# Startup Journey on AWS (canonical)

> Canonical source for the founder's path on AWS, vendored into `start-building-for-startups` and
> `architect-for-startups` (`references/vendored/journey/startup-journey.md`) and kept byte-identical by
> `tools/sync-vendored.py`. Edit this file, then sync. Each skill decides **when** to show the journey;
> this file owns **what** it says. Adapted from the AWS App Monetization team's startup-journey proposal.

The journey is the founder's path from idea to revenue, told as **steps**. Always say "step", never
"stage": in these skills, *stage* means company stage (pre-revenue, seed, Series A, Series B+).

## Steps

| #  | Step         | What it covers                                                              | Skill to name                                                                                                            | Show when                                                                                                                                     |
| -- | ------------ | --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------- |
| 1  | **Plan**     | Choose services that fit your company stage, team, and credits              | `architect-for-startups`; an AI agent as the workload → `agent-advisor`; credits and Activate → `knowledge-base-for-startups` | Always                                                                                                                                        |
| —  | **Migrate**  | Move an existing workload from another cloud or AI provider                 | `gcp-to-aws`, `azure-to-aws`, `heroku-to-aws`, `render-to-aws`; direct model API calls → `llm-to-bedrock`                                 | Only when the code or conversation shows the app runs on GCP, Azure, Heroku, or Render, or calls OpenAI, Gemini, or Anthropic APIs directly. Goes between Plan and Build. |
| 2  | **Build**    | Scaffold and implement the app and its infrastructure                       | `start-building-for-startups`                                                                                            | Always                                                                                                                                        |
| 3  | **Deploy**   | Get it online with IaC and a repeatable release process                     | `start-building-for-startups`; a web app that passed the AWS Amplify gate → `aws-amplify`                              | Always. Name `aws-amplify` only when the Amplify gate passed or the user chose Amplify.                                                                                  |
| 4  | **Secure**   | Tighten IAM, network access, and account settings before real users arrive | `architect-for-startups` (security baseline); a review prompt → `prompt-library-for-startups`                            | Always. There is no dedicated security skill; don't imply one.                                                                                |
| 5  | **Operate**  | Monitor it, investigate incidents, and review releases                      | `operate-on-aws`                                                                                                         | Always                                                                                                                                        |
| 6  | **Monetize** | Set up pricing plans, usage metering, and checkout for paying users        | `monetize-for-startups`                                                                                                  | Always                                                                                                                                        |

`aws-amplify` is a separate skill in the `aws-core` plugin, not part of this plugin. The gate is in
`references/vendored/amplify/amplify-gate.md`.

## Rules

- **Name only skills in the available skills list.** A step whose skill is missing still appears, with no
  skill named. Never name `tf-best-practices` (it runs inside migrations) or
  `contextual-offers-for-startups`.
- **Place the founder on one step** and say why in a few words, from what you saw in the code or the
  conversation. Typical signals: an idea or empty repo → Plan; app code without IaC → Build; IaC but no
  hosting or deploy setup → Deploy; live with demo-grade IAM or auth settings → Secure; live with users →
  Operate; users and sign-in but no billing → Monetize.
- **Orientation, not advice.** The journey never changes or re-ranks a recommendation. If the response ends
  with a contextual-offer line, the journey goes before it.
- **Leave the pitch to the suggestion.** If the same response carries a `monetize-for-startups` suggestion, name
  the Monetize step without describing AWS App Monetization: the suggestion is the one place that describes it.
  The order is the journey, then the suggestion, then any offer line.

## Full form

One line per step: what it covers and, where one applies, the skill. Mark the founder's step. Example:

> **Your path on AWS**
>
> 1. **Plan**: choose services that fit your stage, team, and credits (`architect-for-startups`)
> 2. **Build**: scaffold and implement the app and its infrastructure (`start-building-for-startups`)
> 3. **Deploy**: get it online with IaC and a repeatable release process. *You are here: the frontend has
>    no hosting or deploy setup yet.*
> 4. **Secure**: tighten IAM, network access, and account settings before real users arrive
> 5. **Operate**: monitor it, investigate incidents, and review releases (`operate-on-aws`)
> 6. **Monetize**: set up pricing plans, usage metering, and checkout for paying users (`monetize-for-startups`)

When the skill showing the journey owns a step, write "(this workflow)" instead of its own name.

## Compact form

Two or three sentences: which step this work covers (or moved the founder to), what the next step means
for this project specifically, and which skill can help. After an architecture recommendation:

> This design is your Plan step. Next is Build: `start-building-for-startups` can scaffold it into your
> repo, then Deploy, Secure, Operate, and Monetize follow.

After an implementation:

> The app now deploys with CDK, so your next step is Secure. For this project that means scoping the
> Bedrock permission to the one model you call and turning off auto-confirmed sign-ups. After that,
> `operate-on-aws` can watch it once real users arrive.
