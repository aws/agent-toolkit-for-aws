# Skill reference

The full catalog of the aws-startup-advisor skills, what each one reads and writes, and example prompts. The [README](../README.md) is the short version.

## Agent Skills

| # | Skill | Description | Documentation |
| -- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------- |
| 1 | `architect-for-startups` | Stage-aware AWS architecture guidance for non-agent workloads, tuned to team size, runway, and credits — advice rather than code changes. An AI agent as the workload goes to `agent-advisor` | [SKILL.md](../skills/architect-for-startups/SKILL.md) |
| 2 | `start-building-for-startups` | Interactive discovery flow that gathers requirements, scans the codebase, then writes an AWS scaffold and implementation into the project | [SKILL.md](../skills/start-building-for-startups/SKILL.md) |
| 3 | `agent-advisor` | Runtime selection, migration planning, and an executable proof of concept for AI-agent workloads on AWS | [SKILL.md](../skills/agent-advisor/SKILL.md) |
| 4 | `azure-to-aws` | Six-phase Microsoft Azure to AWS migration. Discovery reads Terraform (`azurerm_*`), a live `az` CLI capture (read-only, consent-gated), a customer-supplied RDfA report archive (read-only, file-only), and application code — not Bicep, ARM templates, or Azure billing exports. Direct OpenAI, OpenRouter, and Anthropic usage-API discovery (read-only, consent-gated) can supplement AI spend; user-stated Azure spend can supply the infrastructure baseline. Generate is opt-in, and the what-if workshop is optional | [SKILL.md](../skills/azure-to-aws/SKILL.md) |
| 5 | `gcp-to-aws` | Six-phase Google Cloud to AWS migration. Discovery reads Terraform, a live `gcloud` capture (read-only, consent-gated), application code, and billing exports. Direct OpenAI, OpenRouter, and Anthropic usage-API discovery (read-only, consent-gated) supplement real AI spend. Generate is opt-in. BigQuery is not mapped to an AWS analytics service | [SKILL.md](../skills/gcp-to-aws/SKILL.md) |
| 6 | `heroku-to-aws` | Six-phase Heroku to AWS migration with deterministic add-on mapping and an optional what-if repricing workshop | [SKILL.md](../skills/heroku-to-aws/SKILL.md) |
| 7 | `render-to-aws` | Render-to-AWS migration with consented read-only Blueprint, CLI, REST, application, and billing discovery; mandatory Clarify; deterministic design and estimates; optional workshop; and opt-in validated artifacts | [SKILL.md](../skills/render-to-aws/SKILL.md) |
| 8 | `llm-to-bedrock` | Rewrite OpenAI, Gemini, or Anthropic API call sites to Amazon Bedrock, evaluate quality, and deliver a git branch. The full migration requires `bedrock-migration-assessment` alongside it. Access-only mode (enable model access, no rewrite) does not | [SKILL.md](../skills/llm-to-bedrock/SKILL.md) |
| 9 | `tf-best-practices` | AWS Terraform authoring posture, security-baseline spec, and a read-only policy gate over generated Terraform | [SKILL.md](../skills/tf-best-practices/SKILL.md) |
| 10 | `operate-on-aws` | Incident investigation, root-cause analysis, and release-readiness review with AWS Ops Agent, with cost, access, and code-egress disclosed up front | [SKILL.md](../skills/operate-on-aws/SKILL.md) |
| 11 | `knowledge-base-for-startups` | AWS Activate FAQ, credits guide, programs, partner offers, sample architectures, and AWS-curated learn articles | [SKILL.md](../skills/knowledge-base-for-startups/SKILL.md) |
| 12 | `prompt-library-for-startups` | AWS-curated copy-paste prompts for AI coding agents, plus downloadable installable agents | [SKILL.md](../skills/prompt-library-for-startups/SKILL.md) |
| 13 | `contextual-offers-for-startups` | Appends at most one relevant AWS Activate partner offer as optional context after another skill's output is final | [SKILL.md](../skills/contextual-offers-for-startups/SKILL.md) |
| 14 | `bedrock-migration-assessment` | Scans your code for OpenAI, Anthropic, Gemini, and OpenRouter calls (or validates a provider-neutral `ai-workload-profile.json`), can measure OpenAI, Anthropic, and OpenRouter usage read-only with your consent, runs the AI-only migration questions, designs a Bedrock target, endpoint, and client API per workload, estimates the monthly Bedrock cost, and on request generates a migration plan with Bedrock client files, a comparison harness, an IAM policy, and a dry-run setup script. On its own it can also check whether your account's Bedrock quotas cover your measured peak traffic and draft the increase request. Needs no infrastructure skill and never edits your code | [SKILL.md](../skills/bedrock-migration-assessment/SKILL.md) |
| 15 | `cost-regression-check` | Prices an infrastructure-as-code change on every pull request before apply: the fixed monthly floor it adds and the change in cost per unit of usage, at list price before credits, against thresholds derived from your monthly ceiling | [SKILL.md](../skills/cost-regression-check/SKILL.md) |
| 16 | `self-hosted-llm-batch-inference` | Recurring offline inference for a self-hosted 1B to 8B model on one GPU with AWS Batch on Spot, vLLM, deterministic shards, and verified completion and capacity release | [SKILL.md](../skills/self-hosted-llm-batch-inference/SKILL.md) |
| 17 | `prefill-aws-activate-credits-application` | Interviews a founder, stages an AWS Activate credits application, and returns a one-time link for them to sign in and submit. Staging only — nothing is submitted on their behalf, and a staged application cannot be looked up again | [SKILL.md](../skills/prefill-aws-activate-credits-application/SKILL.md) |
| 18 | `claude-apps-to-bedrock` | Moves the Claude apps a team uses, Claude Desktop and Claude Code, from Anthropic direct to Claude on Amazon Bedrock without losing claude.ai history. Guides an individual, an IT admin rolling out with Jamf or Intune, or a user on a managed computer. No application code changes; for those use `llm-to-bedrock` | [SKILL.md](../skills/claude-apps-to-bedrock/SKILL.md) |
| 19 | `monetize-for-startups` | Decides when and how a founder should start charging their app's users, adds what's known about the startup, and hands off to `aws-app-monetization` | [SKILL.md](../skills/monetize-for-startups/SKILL.md) |
| 20 | `bedrock-model-access-for-startups` | Requests Amazon Bedrock model access for a startup's AWS account from the coding agent: confirms the signed-in account, asks for standard or all models, submits only after the founder says yes, and reports the request's status. After approval, offers Anthropic's one-time use case step for older Claude models and a first model call | [SKILL.md](../skills/bedrock-model-access-for-startups/SKILL.md) |
| 21 | `supabase-to-aws` | Four-phase Supabase PostgreSQL to Amazon Aurora PostgreSQL migration (assess, mobilize, migrate, modernize). Read-only source discovery, a guided intake, a multi-option Aurora cost comparison, and an explicit plan confirmation come before any AWS write. Offline `pg_dump`/`pg_restore`, native logical replication, or AWS DMS with CDC, plus Supabase SDK to direct PostgreSQL refactoring | [SKILL.md](../skills/supabase-to-aws/SKILL.md) |

`contextual-offers-for-startups` is consulted by the other skills rather than invoked directly: it runs only after a recommendation, plan, or build is already final, and it never influences the technical advice.

### Bundled Resources

Alongside the skills, the plugin ships supporting material the skills load on demand:

- [`skills/shared/`](../skills/shared/) — Canonical reference material shared across skills rather than an invocable skill of its own: the phase-workflow interpreter contract, estimation schemas and complexity tiers, a snapshot of AWS infrastructure rates, phase-status schema, what-if workshop invariants, shared Clarify question fragments, the AI-migration guardrails and Bedrock model references, and the migration-report contract every migration skill renders against: `report/report-decision-core.md` (executive-summary sections, verdict and cost-tier rules) and `report/report-appendix-skeleton.md` (the lettered appendices); `report/report-integration-validation.md`, the cross-track check section that gcp-to-aws, azure-to-aws, and heroku-to-aws add for a combined infrastructure and AI run; plus `estimate/commitment-discount-ranges.json`, the Savings Plan rates the Optimized tier applies. Each skill keeps a thin layer file that supplies its own parameters and declares any exceptions. Each consuming skill carries a byte-identical copy under its own `references/vendored/` so the skill folder stays self-contained.
- [`agents/`](../agents/) — Seven Claude Code subagent definitions: two generic, phase-agnostic migration phase workers (read/write and read/write/shell tiers) plus five specialists for the Bedrock rewrite flow (code analyzer, code rewriter, log ingestor, prompt evaluator, report generator).
- [`tools/`](../tools/) — Contains `model-staleness.py`, which checks the Bedrock model-lifecycle registry's freshness contract (`**Last updated**` / `**Staleness window**`) and that every vendored copy under `skills/*/references/vendored/ai/` is byte-identical to `skills/shared/ai/ai-model-lifecycle.md` (`--strict` also fails on a stale snapshot). It also contains `build-model-catalogs.py`, which renders the per-provider model-selection catalogs from `skills/shared/ai/models/bedrock-model-registry.json` (`--check` fails when they differ), and `model-catalog-drift.py`, which warns when a model the lifecycle registry marks Active is missing from the shared model-selection catalogs in `skills/shared/ai/models/`, or a catalog's `verified_at` is older than the registry's staleness window (`--strict` fails on either).
- [`scripts/`](../scripts/) — Python helpers that validate generated artifacts, emit run summaries, and lint Bedrock model references: a migration report validator, a startup-program artifact check, a plan summary emitter (`emit-plan-json.py`), `integration-validation.py`, which writes `integration-validation.json` for a combined infrastructure and AI run and inserts its report section, `validate-artifacts.py`, which checks every phase artifact in a run directory (or the fixture goldens, in CI) against the contract its `schema-*.md` / JSON Schema publishes — unknown keys, missing required keys, type and enum drift — and `model-id-lint.py`, which fails when a file outside the model catalog names a Bedrock model the lifecycle registry marks excluded or removed, or a fabricated dated Sonnet 4.6 / Opus 4.8 ID. `scripts/artifact-contracts.json` maps artifacts to contracts; `scripts/artifact-contracts-baseline.json` is the explained burn-down list of known contract gaps. `validate-migration-report.py` is the one report gate for all four migration skills (`--profile heroku` declares heroku's PaaS-specific section set); heroku-to-aws and render-to-aws add a second, skill-local pass in their own `scripts/` for checks only their artifacts can answer, and both must pass. The Supabase flow's migration plan and stage report validators and render helpers, and its stage-result record helper, ship inside `skills/supabase-to-aws/scripts/`. `scripts/telemetry/` collects optional usage data: nothing is sent until you accept, no skill depends on it, and `/usage-data` shows the setting or opts out. `scripts/contracts/ai-workload-profile.schema.json` additionally defines the provider-neutral `ai-workload-profile.json` observation contract. `render-to-aws` produces it from application discovery and records `deferred_shared_ai_engine`; `bedrock-migration-assessment` consumes it without requiring an infrastructure skill. `scripts/contracts/aws-design-ai.schema.json`, canonicalized from Azure's prior single-scalar `metadata.ai_source` contract into `skills/shared/ai/schema-design-aws-ai.md`, likewise defines a target-only `aws-design-ai.json` design contract whose `metadata.ai_sources[]`/`metadata.gateways[]` mirror the workload-profile contract exactly; `design-ai.md` in both skills still writes against the prior per-skill shape, so this is a target, not a claim about current output. `scripts/contracts/ai-capability-catalog.schema.json` defines the contract for `skills/shared/ai/ai-capability-catalog.json`, the provider, gateway and host catalog that bedrock-migration-assessment enforces at run time: Design lists a source the catalog does not support as a capability gap instead of designing it, and `readiness.py` refuses a run started by a host the catalog does not list. `scripts/contracts/model-selection-catalog.schema.json` defines the contract for the shared model-selection catalogs in `skills/shared/ai/models/` that agent-advisor's selectors read; each model's `selection_status` (`selectable` or `reference_only`) decides whether it can be picked automatically. `scripts/contracts/estimation-ai.schema.json` and `scripts/contracts/generation-ai.schema.json`, canonicalized into `skills/shared/ai/schema-estimate-ai.md`/`schema-generate-ai.md`, likewise define target-only `estimation-ai.json`/`generation-ai.json` contracts whose `cost_by_source[]`/`artifacts_by_source[]` carry a per-source/per-model traceability chain back through `aws-design-ai.json`'s `metadata.ai_sources[]`/`gateways[]`; bedrock-migration-assessment's Estimate and Generate write them, and gcp-to-aws, azure-to-aws, and heroku-to-aws copy its files.
- [`fixtures/`](../fixtures/) — Reference and regression fixtures for the migration report and estimation artifacts, used to keep generated output within the documented contract. `fixtures/azure-iac-terraform/` additionally carries deterministic asserters that pin the Azure Discover, Clarify, Design, and Estimate contracts against a committed synthetic estate.

## Startup Architecture Advice

The `architect-for-startups` skill answers "what should we build on AWS?" for a workload that is not an AI agent, the way a Startup Solutions Architect would: it establishes the company's stage, team size, runway, and credit position first, then recommends the smallest architecture that clears the bar, and names what to revisit at the next stage.

### How It Works

- **Stage-aware defaults** — Recommendations differ for a pre-revenue prototype and a Series B workload with paying customers; the skill asks before it assumes.
- **Cost and credit awareness** — Options are framed in terms of run-rate and credit burn, so the architecture stretches AWS Activate credits rather than consuming them in a month.
- **Reviews and diligence** — Existing architectures can be reviewed for a fundraise or technical diligence conversation, with gaps ranked by what an investor or acquirer will ask about.
- **Multi-tenant isolation** — For a multi-tenant SaaS, picks a silo, pool, or bridge model per layer and pushes isolation into IAM and the database, so a missing tenant filter fails closed rather than leaking another tenant's data.
- **Advice, not edits** — This skill recommends and reviews. When you want the architecture written into the repository, it hands off to `start-building-for-startups`. When the workload is an AI agent — deploying one, picking its runtime, or moving agents to AWS — it hands off to `agent-advisor`.

### Examples

- "We're pre-seed with two engineers — what should our AWS architecture look like?"
- "Review our architecture before our Series A technical diligence"
- "How do we make our Activate credits last another six months?"
- "Is Aurora Serverless the right call at our stage?"
- "How should we isolate tenants in our pooled SaaS before our first enterprise customer?"

## Guided Building

The `start-building-for-startups` skill runs a structured discovery flow and then writes code. It gathers intent, scope, constraints, and preferences through picker-based questions, infers what it can from the existing codebase, and produces an AWS architectural scaffold and implementation in the project.

### Examples

- "Help me build the backend for our new app on AWS"
- "Scaffold an AWS project for a multi-tenant SaaS MVP"
- "Expand our existing service to add async processing"
- "Refactor this app onto managed AWS services"

## Charging Your Users

The `monetize-for-startups` skill helps a founder decide when and how to start charging their app's users, then hands off to `aws-app-monetization` (AWS App Monetization), which recommends pricing for the founder to approve, sets up plans and checkout, and wires metering and billing into the app.

### How It Works

- **Routes on what it can see** — Whether there's an app yet, whether users exist, and whether billing is already in the code decide what happens. A funding stage adds context only when it's known, and the skill never asks for it.
- **Suggests once, never pushes** — When charging comes up in the middle of other work, it explains the service in a sentence or two and asks once. If billing already works, it says so and stops.
- **Hands off to the AWS App Monetization team's skill** — It uses aws-core's copy or another installed copy first, otherwise the AWS MCP Server catalog, otherwise it offers once to download `aws-app-monetization` and asks the founder to restart. This plugin ships no copy of its own.
- **The founder sets the price** — The skill suggests no price, margin, or tier count. Before the founder says yes, it points to https://aws.amazon.com/app-monetization for what the service does and its current pricing.
- **AWS Activate credits** — Founders can use AWS Activate credits for AWS App Monetization.

### Examples

- "How should we price this?"
- "Add a paywall and a Pro plan to our app"
- "We want to start charging our beta users"
- "Should we do freemium or a free trial?"

## AI Agent Runtimes

The `agent-advisor` skill is the entry point for agentic work on AWS. It covers runtime selection, migration planning for agents already running elsewhere, and building an executable proof of concept, as one phased flow.

### How It Works

- **Runtime selection** — Compares Amazon Bedrock AgentCore, Amazon ECS, Amazon EKS, AWS Lambda, and Lambda MicroVMs against the workload's latency, session, tool-calling, and operational requirements.
- **Migration planning** — Plans a move for existing agent workloads, including adding AgentCore capabilities (memory, gateway, identity, policy, observability) to an agent that already runs on AWS.
- **Durable execution** — Covers running Temporal workers on AWS and the Temporal Cloud versus self-hosted decision. Temporal workflow code is not rewritten into another orchestrator.
- **Proof of concept** — Produces a runnable POC rather than a slide-level recommendation.

The skill requires at least one agentic component. Non-agent compute or data migrations route to `azure-to-aws`, `gcp-to-aws`, `heroku-to-aws`, or `render-to-aws`, and a pure LLM SDK rewrite routes to `llm-to-bedrock`.

### Examples

- "Which runtime should I use for my agent — AgentCore, ECS, EKS, or Lambda?"
- "Move our LangGraph agents to AWS"
- "Add memory and a gateway to the agent we already run on ECS"
- "We orchestrate with Temporal — how does that run on AWS?"

## Cloud Migration

The `azure-to-aws`, `gcp-to-aws`, `heroku-to-aws`, and `render-to-aws` skills run the same six-phase flow: **discover**, **clarify**, **design**, **estimate**, **generate**, and **feedback**. Clarify must finish before design, estimate, or generate, so the plan is never built on unstated assumptions. Generate runs only after you choose to produce the artifacts at the post-estimate decision gate. The what-if workshop is optional and sits beside estimate; it is not an extra phase.

### How It Works

- **Discover** — `azure-to-aws` reads Terraform (`azurerm_*`) and application code, can capture a live subscription through the `az` CLI (read-only, consent-gated), and can parse a customer-supplied Resource Discovery for Azure (RDfA) report archive (read-only, file-only). It does not read Bicep or ARM templates or Azure billing exports; user-stated Azure spend can establish the infrastructure baseline. `gcp-to-aws` reads Terraform, application code, and billing exports, and can capture a live project through `gcloud` (read-only, consent-gated). BigQuery is recorded and left for a specialist; the skill does not pick an AWS analytics service for it. It points users to `bq-assess` as a read-only first step. `azure-to-aws` and `gcp-to-aws` can also read aggregate AI spend when the app calls OpenAI directly, calls it through OpenRouter, or calls the Anthropic API — from the OpenAI Admin API (Usage Read), the OpenRouter API, or the Anthropic Admin API. Each is consent-gated and optional, and none replaces the code scan. `heroku-to-aws` discovers through the authenticated Heroku CLI (read-only, consent-gated) or from `Procfile` and `app.json`. `render-to-aws` reads `render.yaml`, application and billing files, and optionally captures the official Render CLI and an exact GET-only REST allowlist after explicit workspace confirmation and consent; it never uses Render MCP or Render-side mutation.
- **Clarify** — Resolves the requirements that change the target architecture: availability, compliance, data residency, cutover tolerance, and team capacity.
- **Design** — Maps source resources to AWS services using deterministic mapping tables — for example Heroku dynos to AWS Elastic Beanstalk, Heroku Postgres to Amazon RDS or Aurora, Heroku Redis to Amazon ElastiCache for Valkey (the default engine; ElastiCache for Redis OSS is also selectable), Heroku Kafka to Amazon MSK, Cloud SQL to Amazon RDS, GKE to Amazon EKS, Cloud Run to AWS Fargate, Azure App Service to AWS Elastic Beanstalk, AKS to Amazon EKS, Azure SQL to Amazon RDS, and Cosmos DB to Amazon DynamoDB or DocumentDB. `render-to-aws` adds ordered exactly-one selectors — for example Render static sites to Amazon S3 and CloudFront, Render services to Elastic Beanstalk or AWS Fargate according to management model, Render Postgres to one selected PostgreSQL target, Render Key Value to Amazon ElastiCache, and Render persistent disks to one storage target.
- **Estimate** — Costs the target architecture from the plugin's bundled rate reference data and a documented cost algorithm, with an estimation schema and complexity tiers so two runs of the same workload agree. Every skill prices the same three tiers the same way: **Balanced** is the right-sized design the generated Terraform implements, **Premium** is Balanced plus the Multi-AZ uplift, and **Optimized** is Balanced with Savings Plan discounts applied only to eligible lines; when two tiers come out equal, the report says why. The bundled rates are us-east-1 rates: for another target Region the estimate multiplies them by per-Region factors (32 Regions), and offers once to read that Region's current prices from the AWS Price List instead if you sign in to AWS (`aws login`; the plugin's AWS MCP Server connection then uses those credentials, and declining changes nothing else). Estimates are planning figures; confirm them against the [AWS Pricing Calculator](https://calculator.aws/) before committing budget.
- **Generate** — Emits migration artifacts, including Terraform, gated by the `tf-best-practices` policy check and a validated migration report. On the infrastructure route, `heroku-to-aws`, `gcp-to-aws`, `azure-to-aws`, and `render-to-aws` also emit `baseline.tf` — an account-wide security baseline (GuardDuty, CloudTrail, IMDSv2, EBS encryption, budget alerts) — with AWS Config and Security Hub controls added when the declared compliance set includes SOC 2, PCI, HIPAA, or FedRAMP. `gcp-to-aws`'s AI-only and billing-only routes emit monitoring or skeleton Terraform instead and skip the baseline. `azure-to-aws` also writes numbered migration scripts (prerequisites, data, container images, secrets, validation) that preview by default and change nothing without `--execute`; none runs during Generate. Its data script copies PostgreSQL and MySQL offline and holds on AWS DMS and every other engine, because no replication workflow is tested.
- **Workshop mode** — After estimate, `azure-to-aws`, `gcp-to-aws`, `heroku-to-aws`, and `render-to-aws` can reprice region, high-availability, compute, and AWS Graviton scenarios without repeating discovery.
- **Credits handoff** — Get $1,500 in AWS Promotional Credits for your migration when you create an assessment. Migrating a larger workload? You may be eligible for more. Talk to your AWS representative. Final eligibility determined by AWS. At the start of an infrastructure assessment on Azure, GCP, or Heroku, or a mixed (infrastructure plus AI) assessment on GCP or Heroku, the skill explains that completion can produce `plan.json`, which can be uploaded to [AWS Startup Advisor](https://startups.aws.com/startups/en-US/migrate/credits?source=plugin). Azure, GCP, and Heroku write importable plans at Estimate when the user chooses done-for-now and again after Generate completes, and link to AWS Startup Advisor's import page (https://startups.aws.com/migrate/plans/import). There the user signs in, uploads the file, and sees the AWS migration credits they qualify for. Azure maps to the importer's `AZURE` platform for infrastructure-only runs. It returns `PLAN_SKIP` (no file, migration unaffected) for an AI-only run, as GCP does, and for a mixed infrastructure plus AI run, because Azure's estimate records no overall accuracy band the writer accepts for a combined plan. Render writes an importable plan too: its writer maps to the importer's `RENDER` platform for infrastructure runs, the skill shows the same notice at the start of a fresh assessment, and it runs the same fail-open handoff after Estimate and after Generate.

### Examples

- "Migrate us off Heroku to AWS"
- "Migrate our Render Blueprint and live services to AWS"
- "Move our Azure estate to AWS — map AKS onto EKS"
- "We want to move from GCP — what would this cost on AWS?"
- "Map our Cloud Run services onto Fargate"
- "Reprice the migration with Graviton in us-west-2"

## Database Migration

The `supabase-to-aws` skill moves a Supabase PostgreSQL database to Amazon Aurora PostgreSQL. It does not follow the six-phase flow above. It runs four phases: **assess**, **mobilize**, **migrate**, and **modernize**. Assess discovers the source read-only, runs the intake, compares Aurora pricing options, and gets your explicit confirmation of the plan before any AWS resource is created or any application code changes. Before it asks, Assess writes a shareable migration plan (`migration-plan.html` and a Markdown twin) and a `cost-estimate.json`, then offers three choices: confirm and continue to Mobilize, save the plan and stop, or adjust an answer and regenerate the plan.

### How It Works

- **Assess** — Reads the Supabase schema, extensions, row-level security, and feature usage (Auth, Storage, Realtime, Edge Functions) through the Supabase MCP, `psql`, or SQL you run yourself. Detects IPv4 or IPv6 connectivity, asks only what it cannot infer, and compares On-Demand, Reserved Instance, Savings Plan, and Serverless v2 options.
- **Mobilize** — Assesses the VPC, provisions Aurora in a private subnet, migrates the schema, and sets up native logical replication or AWS DMS infrastructure when the path needs it.
- **Migrate** — Runs the selected path: offline `pg_dump`/`pg_restore`, native logical replication, AWS DMS with CDC, or a hybrid. Refactors the Supabase SDK to direct PostgreSQL on a migration branch and tests it on a preview deployment before cutover.
- **Modernize** — Tunes the Aurora cluster, reviews HA and DR, and re-evaluates cost.

Mobilize, Migrate, and Modernize each write a validated Markdown and HTML stage report from a results file. On the online path, the skill records its AWS DMS decisions before it runs any DMS command.

Aurora stays private. Platforms outside the VPC, such as Vercel, connect through Aurora Data API with OIDC federation, never static AWS keys. Supabase access is read-only unless you run a source-side change yourself. The skill changes the Supabase backend side only. It does not move or reconfigure web hosting.

### Examples

- "Migrate my Supabase database to Aurora PostgreSQL"
- "Move off Supabase — we need a private VPC and FedRAMP"
- "Replace Supabase Auth with Cognito and refactor supabase-js to direct PostgreSQL"
- "Connect my Vercel app to Aurora without static AWS keys"

## AI Stack Migration

The `llm-to-bedrock` skill is a focused model and SDK rewrite. It assesses the codebase, rewrites OpenAI, Gemini, or Anthropic API call sites to Amazon Bedrock, evaluates the rewritten behavior against a golden prompt set, and delivers a ready-to-review git branch with a migration report.

**A full migration requires `bedrock-migration-assessment` installed alongside it.** Assess runs that skill's discover, clarify, design, and estimate phases in the same session, then checks the run with its readiness script before any rewrite starts. Installing `llm-to-bedrock` on its own stops there. Access-only mode does not need it: it checks the models you name, walks the access step for each, and stops, with no rewrite and no branch. Install the pair for a migration:

```bash
npx skills add aws/agent-toolkit-for-aws/plugins/aws-startup-advisor/skills --skill llm-to-bedrock --skill bedrock-migration-assessment
```

(The `--skill '*'` install in the [README](../README.md#install) already includes both.)

When `bedrock-migration-assessment`'s Discover captured real spend from the OpenAI Admin API, the OpenRouter API, or the Anthropic Admin API (consent-gated, read-only), `llm-to-bedrock` reuses that usage profile as the cost baseline instead of extrapolating from the golden prompt set. An earlier `gcp-to-aws` or `azure-to-aws` assessment is not reused: run Assess again.

`bedrock-migration-assessment` is the provider-neutral AI engine extracted from `gcp-to-aws` ([#389](https://github.com/aws/agent-toolkit-for-aws/issues/389)). It scans application code for AI providers, models, gateways, workloads, and agents and their tools, or accepts a provider-neutral `ai-workload-profile.json` (rejecting the older GCP-shaped profile by name), can measure OpenAI, Anthropic, and OpenRouter usage through their read-only admin APIs with consent, asks the AI-only Clarify questions, writes `aws-design-ai.json` in the provider-neutral design contract, prices it in `estimation-ai.json`, and, when you opt in, writes `generation-ai.json` and an `ai-migration/` folder of artifacts. It never edits your code. It does not depend on any infrastructure skill.

Model mapping is compatibility-guided rather than one-to-one parity. Validate prompts, tool-calling behavior, and evaluation metrics before cutover.

### Examples

- "Migrate our OpenAI calls to Bedrock"
- "Move off the Gemini API to Amazon Bedrock"
- "Which Bedrock model is closest to what we use today?"
- "Score our prompts against Bedrock before we switch"

## Startup Reference Content

Two skills serve AWS-curated content rather than performing work on your account:

- **`knowledge-base-for-startups`** — AWS Activate FAQ, credits guide, programs, partner offers, sample architectures, and learn articles spanning generative AI, cloud architecture, cost optimization, security, fundraising, and go-to-market. Answers come from the bundled `references/` tree.
- **`prompt-library-for-startups`** — The approved subset of the AWS Startups prompt library: copy-paste prompts for AI coding agents (MVP scaffolding, RAG chatbot on Amazon Bedrock, security baseline evaluation, read-only cost optimization audit, GPU quota requests, Amazon EKS on Spot) plus downloadable installable agents. Anything not bundled is in the full library at [startups.aws.com/prompt-library](https://startups.aws.com/prompt-library).

Neither skill can look up account-specific state such as your credits balance, Activate membership, or application status. Those questions belong at [AWS Startups](https://aws.amazon.com/startups/).

### Examples

- "Am I eligible for AWS Activate credits?"
- "Show me a sample architecture for a RAG application"
- "Give me a prompt to set up a security baseline"
- "Which Activate provider credits apply to us?"

## Operating on AWS

The `operate-on-aws` skill connects a startup with no dedicated DevOps or SRE engineer to [AWS Ops Agent](https://aws.amazon.com/devops-agent/) (formerly DevOps Agent), which investigates incidents autonomously, finds probable root cause, and reviews pull requests before they ship. Ops Agent is metered, so the skill states cost and access up front and asks before setting anything up.

### How It Works

- **Detect first** — Checks for an existing Ops Agent connection and goes straight to work if there is one. Someone already set up is never walked through setup again.
- **Recommend only when it fits** — Looks for evidence of a live workload or active pull requests, and recommends nothing to a team with neither.
- **Safe defaults with one explicit approval** — Before first-time AWS Ops Agent setup, the skill explains the two-month new-customer free trial, applicable AWS Activate credit coverage, standard pricing, potential charges, and the account-wide read access and diagnostic permissions required for investigations. It then asks **one Yes/No question covering both cost and account access**, and waits for Yes before creating or connecting resources. AWS credit checks use existing permissions when available and never block setup solely because billing details are inaccessible. Release-readiness reviews are offered as a separate optional choice after setup; automated verification testing and code egress stay off unless you say Yes to them. This setup does **not** enable Directed Actions or create elevated infrastructure-remediation permissions; findings and proposed fixes remain recommendations. Say stop during setup and the skill halts and rolls back what it created; say stop after setup and it cancels or pauses the work, keeping the setup.
- **Propose, never apply** — Findings and proposed fixes are shown for approval; nothing is changed in the account without an explicit decision.

The Ops Agent MCP server is region-specific and per-user, so the skill registers it during setup rather than the plugin declaring it. If the [`aws-agents-for-devsecops`](../../aws-agents-for-devsecops/) plugin is already installed, the skill reuses its `aws-ops-agent` connection instead of creating a second one, and renames a legacy `aws-devops-agent` entry (versions before 2.0.0) to `aws-ops-agent`, and still asks for the same approval before any first-time setup.

### Examples

- "Our API has been returning 502s since the last deploy — what broke?"
- "Is this PR safe to merge?"
- "Set up AWS Ops Agent for us — what will it cost?"
- "Pause Ops Agent, we're burning credits"

## Cost Regression Checks

The `cost-regression-check` skill reports what an infrastructure change adds to the AWS bill on the pull request that adds it, before apply. It is for a company that pays from a fixed monthly ceiling, often funded by credits, where a new NAT gateway or database minimum can take a visible share of the budget before the product has users.

### How It Works

- **Two numbers, not one** — Each pull request gets the fixed monthly floor the change adds at zero traffic and the change in cost per unit of your own usage, so a blended estimate cannot hide which one moved.
- **Thresholds from your ceiling** — Absolute thresholds derived from the monthly ceiling live in a reviewed file in the repository, with an owner, rather than a percentage of last month's bill.
- **List price before credits** — Every number is the public on-demand price, so the comment describes the bill that arrives when credits run out.
- **Set up once, no model per pull request** — The skill adds a CI job and a repository-owned cost script that runs after plan, synth, or change set. It starts advisory and blocks only after estimates are checked against the bill.

It works with Terraform, AWS CDK, and AWS CloudFormation, and defers to the `aws-core` plugin's skills for pricing data, IaC mechanics, and billing comparisons, so install `aws-core` alongside it.

### Examples

- "What will this Terraform PR add to our monthly AWS bill before we apply it?"
- "Add a cost check to every pull request that flags new fixed costs against our $3,000 monthly ceiling"
- "Set up Infracost in CI so the bill owner sees the cost of each infrastructure change"

## Self-Hosted LLM Batch Inference

The `self-hosted-llm-batch-inference` skill builds a repeatable offline inference path for a self-hosted 1B to 8B generative model, for a startup that wants GPU economics without running an ML platform.

### How It Works

- **One Batch job per corpus run** — AWS Batch on Amazon ECS Managed Instances Spot runs vLLM on one GPU, with model weights staged in Amazon S3 and the corpus split into deterministic shards.
- **Spot without babysitting** — Bounded retries and resumable shards recover from Spot interruption automatically.
- **Nothing idle** — Sizing comes from the measured prompt and model footprint, networking avoids an idle cost floor, and GPU capacity scales in to zero when the job ends.
- **Verified, not assumed** — A run succeeds only after output records reconcile with input, and verification confirms the GPU capacity is gone.

It is not for online endpoints, training, embeddings, or multi-GPU inference. For moving managed-API model calls to Amazon Bedrock, use `llm-to-bedrock`. It defers to the `aws-core` plugin's skills for container, IAM, storage, and cost mechanics, so install `aws-core` alongside it.

### Examples

- "Run nightly batch inference with Llama 3.1 8B over our document corpus on Spot GPUs"
- "Set up AWS Batch to classify a million support tickets with a self-hosted model"
- "Our offline LLM jobs keep losing work to Spot interruptions. How should we structure them?"
