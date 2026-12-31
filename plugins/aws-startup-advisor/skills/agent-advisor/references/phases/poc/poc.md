---
_phase: poc
_title: "POC — Deployment plan + deployable proof-of-concept"
_requires_phase: migration-plan
_input:
  - design.json
  - confirm.json
_fragments:
  - _id: poc-report
    _trigger: { _always: true }
    _file: phases/poc/poc-report.md
_assemble:
  _file: phases/poc/poc-assemble.md
_produces:
  - plan.md
_advances_to: complete
_preconditions:
  - _check_file_exists: [design.json, confirm.json]
    _on_failure: _unrecoverable
  - _validate_json: [design.json, confirm.json]
    _on_failure: _unrecoverable
_postconditions:
  - _check_file_exists: plan.md
    _on_failure: _halt_and_inform
  - _assert: "a deployment plan (plan.md) and a runtime-appropriate POC under poc/ were written (Step 3 dispatch on each unit's effective_runtime — the consolidated superset when platform.mode is consolidated, else the unit's resolved runtime — NOT the raw split verdict), with the exact invocation_model_id only when that workload's model-verification status is passed (otherwise a TODO: verify placeholder — never a fabricated or merely catalog-derived id) and deploy.sh guardrails; Mode B additionally left a created-resources ledger + cleanup.sh"
    _on_failure: _halt_and_inform
---

# Phase: POC — Deployment plan + deployable proof-of-concept

Reached after the user confirms **Gate 2** — on Build paths (`build_scratch` /
`build_deploy`), or on `migrate` with a completed migration plan. Runs for ANY winning
runtime: agentcore / ecs / eks / lambda / lambda_microvms — the artifacts differ by
runtime (Step 3 dispatch), the flow does not. Completes the **idea → plan → deploy**
journey: it first writes a **deployment plan** (`plan.md` — the staged "how to stand this
up" steps), then a complete, deployable POC the user runs themselves.
In **Mode A (deliverables — the default)** this phase generates files only — it NEVER runs
deploy commands, never touches the user's AWS credentials, and never creates real
resources; the user reviews the plan + artifacts, then runs `./deploy.sh` themselves.
**Mode B (assisted build)** is an explicit opt-in chosen at Gate 2b (Step 0) that executes
the generated deploy steps in the user's account under the Step 4 safety contract.

## When this phase runs

- entry_point ∈ {`build_scratch`, `build_deploy`}, the PRIMARY unit's `effective_runtime` in
  {agentcore, ecs, eks, lambda, lambda_microvms} (the primary is always an agent unit per Clarify's scope gate). In a MULTI-unit system every unit still gets its own POC per Step 3 dispatch,
  including non-agent `batch`/`fargate`/`serverless_workers` units (their shapes are in
  `poc-shapes.md`, and a model-less non-agent unit omits Bedrock wiring); the gate keys on the
  primary agent unit, but the POC generation covers all units.
- For `migrate`: POC runs when `phases.migration_plan == "completed"` (the POC implements the
  produced plan), OR when the plan stage resolved `not_applicable` with
  `migration_plan_unavailable == "engine_absent"` in `.phase-status.json` — a standalone
  deployment that does not bundle the migration engine (migration-plan.md Step -1). In that
  second case the POC is **design-backed**: build from `design.json` alone and label it
  "not plan-backed" exactly as Step 1 already prescribes for a skipped Stage 2. Otherwise —
  the user declined the plan, or it is missing for any other reason — migrate has nothing to
  implement and the flow completes after Generate/handoff.
- This phase is only loaded after the user confirmed **Gate 2** (asked in generate.md Step 7
  or migration-plan.md Step 6).

## Step 0 — Gate 2b: choose the POC mode

Ask via AskUserQuestion:

> "How do you want the POC delivered?"
>
> - **Mode A — Generated deliverables (recommended):** I generate the deployment plan, agent
>   code, and deploy script; you review and run `./deploy.sh` yourself. Nothing touches your
>   AWS account until you run it.
> - **Mode B — Assisted build:** after generating the same deliverables, I execute the deploy
>   steps in your AWS account with you — confirming your AWS identity first and asking before
>   every resource-creating or billable step. Creates real, billable resources.

Record the choice. Steps 1–3 run for BOTH modes (Mode B builds on Mode A's artifacts);
Step 4 runs ONLY for Mode B; Steps 5–6 run for both.

## Step 1 — Read inputs

Read `$RUN_DIR/design.json` (verdict, deployment_model, agentcore_services,
model_recommendation) and `$RUN_DIR/confirm.json` (confirmed deployment model + services). The
recommendation doc + diagram already exist from Generate; POC builds on those decisions.
If `$RUN_DIR/model-verification.json` exists, read it as the only live account-invocability
evidence.

**Plan-backed POC (Stage 2 ran):** if `.phase-status.json` has `migration_plan_ctx` and
`phases.migration_plan == "completed"`, ALSO read
`<migration_plan_ctx.migration_dir>/aws-design-ai.json` — via the recorded path ONLY, never
by re-globbing `.migration/` (a glob can pick up a stale run). When present, it supplies
implementation detail but MUST NOT replace the advisor-confirmed model/path in `design.json`.
If Stage 2 did not
run (skipped / not applicable / failed), proceed from `design.json` alone — the pre-existing
behavior — and label the POC "not plan-backed" in plan.md.

**Framework-migration POC (the 3-F trigger):** when plan-backed AND
`aws-design-ai.json.ai_architecture.code_migration.primary_pattern == "framework"` AND
`migration_path` is NOT `"mantle"` or `"gpt-oss"`, the POC is the **user's own app,
migrated** (Step 3-F) — not a hello-agent. In that case also read from
`migration_plan_ctx.repo` every original source file listed in
`code_migration.files_to_modify[]`. If a listed file does not exist in the repo, warn and
skip it; if NONE of the listed files exist, fall back to the hello-agent template and label
the POC "plan could not be applied — see aws-design-ai.json" in plan.md and the README.
Key the trigger on `primary_pattern` (a schema'd, checklist-enforced field) — NOT on the
`migration_path` string, whose value is free-form outside mantle/converse/gpt-oss.

## Step 2 — Resolve the Bedrock model id per unit (verify, don't guess)

**For EACH unit** in `design.json.units[]` **whose `model_recommendation` is non-null**, resolve
the Bedrock model id for that unit — the recommendation and the POC code MUST agree **per unit**.
A multi-unit system where the POC code for one unit uses a different model than that same unit's
recommendation is a bug. (This is per-unit, not per-system: it is perfectly correct for
content-review to run Nova Lite while support-chat runs Sonnet — as long as EACH unit's POC
matches THAT unit's recommendation.)

**Model-less units.** A non-agent unit (batch/service/light_io/temporal_worker_poll) can have
`model_recommendation: null` — it calls no Bedrock model. For such a unit do NOT resolve or
fabricate a model id: its POC omits all Bedrock wiring (no model env var like `BEDROCK_MODEL_ID`,
no `bedrock:InvokeModel` IAM permission, no model-access prerequisite in the README, no
model-invocation code) — the generated POC is the runtime shape ALONE (container/job + its
trigger), never a Bedrock-calling agent. This applies to a model-less SECONDARY unit in a mixed
system (the primary is always an agent unit per Clarify's scope gate). Only dereference
`model_recommendation.model` when it is non-null.

**`design.json` is the single source of truth for model and API path.** Its per-unit
`model_recommendation` is the accepted output of Model Recommend. Migration Plan validates that
contract but never replaces it. Resolve each unit's model and `api_path` from ITS OWN entry;
never take one unit's decision from another or from a run-wide plan scalar.

For each unit, `design.json.units[<id>].model_recommendation.model` carries the selected
path-specific model ID (for example, `anthropic.claude-sonnet-5`).
`model_recommendation.invocation_model_id` is the exact account-callable ID only after CRIS
resolution. These identities must remain separate.

Use an invocation ID in runnable code only when that unit's `model-verification.json` record
has `status: passed` and exactly matches the recommendation's `api_path` and
`invocation_model_id`. A catalog date, an AWS MCP Server lookup, user acceptance, or a non-null
CRIS-shaped string is not proof of account access. If the probe was not run, failed, or needs
resolution, write a clearly marked `TODO: verify model id` placeholder in generated files and
state that the POC has not established runnable model access.

Separate-modality entries under `additional_targets` (embeddings, images, audio) with
`status: unresolved` have no chosen model id. Never invent one: emit a `TODO: select and verify
<capability> model/service` placeholder naming the recommendation's `service`, and keep the
capability out of the runnable text-model path.

Mode A does not access AWS credentials, so it never runs a new probe. In Mode B, if live
verification is missing, ask before the billable model call and run
`scripts/verify_model_path.py` against the recommendation. Never substitute another model when
the probe fails. To change a model/path/profile, update the Model Recommend input, rerun the
engine, and reconfirm.

**Plan-backed cross-check (optional):** when `aws-design-ai.json` is loaded you may confirm a
unit's id against its OWN matching design block — match the block whose `source_paths[]`
overlap that unit's `evidence` (NOT `design_blocks[0]`, which is only the first unit's block).
The block's `target_bedrock_model` and path should equal `model_recommendation` because Step 3.5
validated them. If they differ, stop and return to Model Recommend; do not choose one silently.

**Strip environment annotations from the model id.** The running assistant's model name may
carry a context-window annotation like `[1m]` (e.g. `us.anthropic.claude-sonnet-5[1m]`).
That suffix is a harness label, NOT a valid Bedrock model/inference-profile id — a Bedrock
call with it 404s. Before writing the id into any generated file, strip any trailing
`[...]` bracket annotation. The id you emit must be exactly what Bedrock accepts (e.g.
`us.anthropic.claude-sonnet-5`). If unsure of the exact id, use the `TODO: verify model id`
placeholder rather than a bracket-tagged string.

**Single-unit path:** when `units[]` length is 1, the above logic applies to the one unit —
resolve from `design.json.units[0].model_recommendation`, not a system-level field. The
model id is always per-unit.

## Step 2.5 — Write the deployment plan (`$RUN_DIR/plan.md`)

Before generating any code, write the **deployment plan** — the "how to stand this up" bridge
between the recommendation (what to build) and the POC files (the built artifacts). This is the
**plan** in idea → plan → deploy. Write it to `$RUN_DIR/plan.md`. Keep it concrete and staged;
derive every item from `design.json` / `confirm.json` — plus, when plan-backed, from
`aws-design-ai.json`: stage the steps to implement the migration plan's design blocks
(one stage per design_block where sensible), and add a final "full migration" pointer to
the complete guide in `migration_plan_ctx.migration_dir`. Never from assumptions. Include:

The plan is the deploy source-of-truth for whatever runtime the POC actually targets — it MUST
match each unit's **effective runtime** (Step 3 dispatch), never assume AgentCore. Key items 1–3
on the effective runtime:

1. **Goal** — one line: stand up a POC of the user's agent/workload on its effective runtime
   to validate it. (AgentCore → "validate the agent loop"; ECS/EKS/Fargate → "validate the
   container + Bedrock connectivity" for a model-bearing unit, or just "validate the container
   runs" for a model-less unit; Lambda → "validate the function + trigger"; Lambda MicroVMs
   → "validate the microVM function (or standard-Lambda fallback if unverified)"; AWS Batch →
   "validate the job submits and runs"; Temporal worker → "validate the worker connects and picks
   up tasks".) Never claim "Bedrock connectivity" for a unit whose `model_recommendation` is null.
2. **Prerequisites** — AWS account + credentials, target region, **Bedrock model access for the
   resolved model id ONLY when the unit is model-bearing** (a model-less non-agent unit —
   `model_recommendation: null` — has NO Bedrock prerequisite; omit it), plus the runtime's
   tooling: Node.js 20.12+ and the AgentCore CLI (`npm install -g @aws/agentcore`) for AgentCore,
   plus `uv` when the runtime is a direct code deploy (the 3a–3e hello-agent); Docker + AWS CLI +
   Terraform for ECS / Fargate / Lambda / Lambda MicroVMs / Batch; Docker + AWS CLI + **`kubectl` +
   an existing EKS cluster (no Terraform)** for EKS. Only list the tools the effective runtime
   actually needs. Mark any `TODO: verify` items.
3. **What gets created** — the AWS resources THIS runtime's shape provisions (from
   `poc-shapes.md`): AgentCore Runtime (or Harness) + confirmed services for AgentCore, all in
   the project's CloudFormation stack `AgentCore-<project>-<target>`, plus the account-wide CDK
   bootstrap stack (`CDKToolkit`) if this account/region has none yet — `agentcore deploy`
   creates it, and teardown does not remove it; the resources in the
   shape's Terraform create-allowlist for ECS/Fargate/Lambda/Lambda MicroVMs/Batch; for EKS, the
   Kubernetes objects `kubectl apply` creates in the `agent-advisor-poc-<run_id>` namespace (no
   cluster, no Terraform-managed AWS resources) — so the user knows the blast radius and that it
   is billable.
4. **Staged steps** — numbered, each with a **verification** and, where relevant, a **rollback**.
   Match the stages to the POC variant:
   - **Harness (3-H):** Stage 1 review generated `harness.yaml` + `system-prompt.md` → values
     match intent. Stage 2 (Gateway) point at your existing API/MCP endpoint → endpoint reachable.
     Stage 3 `./deploy.sh` → `agentcore status` shows deployed/READY. Stage 4 smoke test via
     `agentcore invoke --harness <name> --prompt "<prompt>"` (add `--target <name>` when the
     aws-target is not named `default`).
     Stage 5 (Memory) validate cross-session recall — recall needs a stable actor identity
     across invocations and long-term extraction is asynchronous; allow a few minutes.
   - **Framework migration (3-F):** Stage 1 review the migrated files (diff vs your original
     code — the changes come from the migration plan) → changes match aws-design-ai.json.
     Stage 2 run the compile check locally (`python -m py_compile` on each .py) → all pass.
     Stage 3 (optional, needs deps + AWS creds) run the entrypoint server locally and POST
     `/invocations` → model responds. Stage 4 `./deploy.sh` → `agentcore status` shows the
     runtime deployed/READY. Stage 5 smoke test: `agentcore invoke --runtime <name> --payload
     '{"prompt": "..."}'` (the CLI POSTs it to `/invocations`) with a real prompt → model responds.
   - **Hello-agent (3a–3e):** Stage 1 review `agent.py` + `pyproject.toml` → values match intent.
     Stage 2 `./deploy.sh` → `agentcore status` shows the runtime deployed/READY. Stage 3 smoke
     test: `agentcore invoke --runtime <name> --payload '{"prompt": "..."}'` → model responds.
     Stage 4 (Memory, if enabled) validate recall.
     For every non-AgentCore runtime below, Stage 1 reviews the generated code + the shape's IaC
     against `poc-shapes.md`'s create-allowlist, and Stage 2 runs the local compile/build check
     (`python -m py_compile`; `docker build` where the shape has a Dockerfile). The deploy and
     smoke stages differ PER RUNTIME — match the shape exactly, do not assume Terraform + run-task
     for all:
   - **ecs / fargate (`ecs-poc.tf`):** Stage 3 `./deploy.sh` (typed-confirm, build/push image,
     `terraform apply`) → resources created. Stage 4 smoke: one-off `aws ecs run-task` /
     `execute-command` that curls the container's localhost endpoint → responds.
   - **eks (`k8s/*.yaml`, requires an existing cluster):** Stage 3 `./deploy.sh` (build/push image,
     then `kubectl apply -f k8s/` into `agent-advisor-poc-<run_id>`) → pods Ready. Stage 4 smoke:
     `kubectl port-forward` + local curl → responds. NOT Terraform, NOT run-task.
   - **lambda (`lambda-poc.tf`):** Stage 3 `./deploy.sh` (`terraform apply`) → function created.
     Stage 4 smoke: `aws lambda invoke` (or trigger via the SQS event source) → returns.
   - **lambda_microvms:** Stage 3 `./deploy.sh` per the lambda_microvms shape → deployed. Stage 4
     smoke depends on the fallback state (`poc-shapes.md` lambda_microvms rule): if the MicroVMs
     config was MCP-verified this run (`microvms.tf` enabled), invoke the microVM endpoint per the
     shape; if NOT verified (`microvms.tf.disabled` stays disabled — the POC deployed as standard
     Lambda), use the standard Lambda smoke path (`aws lambda invoke`). Never assume a microVM
     endpoint exists when the config is unverified.
   - **batch (`batch-poc.tf`):** Stage 3 `./deploy.sh` (`terraform apply`) → job definition/queue
     created. Stage 4 smoke: `aws batch submit-job` then poll to SUCCEEDED.
   - **temporal_worker_poll:** Stage 3 `./deploy.sh`; Stage 4 the connectivity-and-pickup smoke
     worker on the isolated `poc-smoke-<run_id>` queue → the target result comes back.
   - Rollback — match the runtime: **AgentCore (code, 3-F, and Harness alike)** → from the project
     directory `deploy.sh` created, `agentcore remove all --yes` (empties `agentcore.json`; code
     under `app/` is kept) then `agentcore deploy --yes` (with nothing declared, deploy deletes
     that project's `AgentCore-<project>-<target>` stack — only what this project deployed; it
     does not touch the shared `CDKToolkit` bootstrap stack). Both commands are destructive — the
     `--yes` skips their confirmation prompt, so show the user the project name and target first;
     **ecs / fargate / lambda / lambda_microvms / batch** →
     `terraform destroy` against the shape's `.tf` (plus deleting the ECR repo if the shape created
     one); **eks** → `kubectl delete -f k8s/` (deletes exactly what `kubectl apply` created — the
     `agent-advisor-poc-<run_id>` namespace; NOT `terraform destroy`), per `poc-shapes.md`. Never
     tell a non-AgentCore plan to run `agentcore remove` / `agentcore deploy`.
5. **Cost note** — POC-scale is small but non-zero; point to recommendation §10, no dollar figures.
6. **Open placeholders** — the `TODO: verify` items (model id / CLI flags / teardown) to confirm
   against AWS docs before deploying.

The `deploy.sh` and `README.md` generated in Step 3 must stay consistent with this plan (same
stages, same placeholders). If they diverge, the plan is the source of truth for the sequence.

## Step 2.6 — Bedrock security posture (every model-bearing unit, every runtime)

Runs for **every unit whose `model_recommendation` is non-null**, on any effective runtime —
**including the AgentCore 3-H / 3-F / 3a–3e branches**, which do not load `poc-shapes.md`. Omit it
entirely for a model-less unit (`model_recommendation: null`). This is why the step lives here and
not only in `poc-shapes.md`: on the `poc-shapes.md` runtimes the Bedrock IAM is emitted by the
`iam_policy.py` CLI, which has no `--guardrail` option, so its statements are **unconditioned** (no
`bedrock:GuardrailIdentifier` pin); on the AgentCore 3-H / 3-F / 3a–3e branches the model is called
with the **AgentCore Runtime execution role** that `agentcore deploy` creates
(`references/decision-refs/agentcore.md` § Serving & security notes), which the helper never touches.
Either way the guardrail is unattached unless the plan says otherwise.

Load `references/vendored/ai/ai-security-core.md` and record, as its own `plan.md` stage and in the
top-level `poc/README.md`, the Bedrock controls the user applies before the workload leaves
prototype:

- **Baseline (recommended on every model-bearing POC, regardless of regime).** A **Bedrock
  Guardrail** with a prompt-attack filter (Part 1 rows 1, 3), **model-invocation logging** to a
  KMS-encrypted sink (row 6), and a **per-principal token budget + throttle** on the Bedrock spend
  the deploy emits (row 11, free).
- **Guardrail enforcement is path-specific (Part 4), not a blanket pin.** On a unit whose
  `model_recommendation.api_path` is `runtime_converse` or `runtime_invoke` — a native
  Converse/InvokeModel call on a guardrail-supporting model — pin the guardrail in IAM: the guarded
  policy is the helper's `generate_policy(guardrail_arn=…)` shape (an Allow with the
  `bedrock:GuardrailIdentifier` `ArnLike` condition, its paired `BedrockInvokeModelDenyWithoutGuardrail`
  `ArnNotLike` Deny, and a `bedrock:ApplyGuardrail`/`GetGuardrail` grant), so a call that omits the
  guardrail fails closed. Attach these statements to the unit's Bedrock-calling role — the
  task / function / job role on the `poc-shapes.md` runtimes, or the **AgentCore Runtime execution
  role** (`agentcore deploy`'s, per `references/decision-refs/agentcore.md`) on an AgentCore unit. The
  CLI used in the shape's IAM-grant step cannot emit this (no `--guardrail` flag), so it is a
  deliberate follow-up once the guardrail exists, not a re-run of that command — and on AgentCore
  there is no helper step at all; the statements are added to the Runtime execution role by hand. On
  the `messages`, `chat_completions` / `responses` and `mantle_*` paths the
  `GuardrailIdentifier` key is **not honoured** — apply the guardrail with the **`ApplyGuardrail`
  API in application code** instead.
- **Compliance-keyed escalation.** The managed-PII filter, `bedrock-runtime` VPC endpoints, CMK, and
  the EU-AI-Act / NIST-ISO obligations (Part 1 rows 2, 5, 8; Parts 7–8) are keyed to the run's
  `compliance` answer and are named in `recommendation.md` §9b (Generate reads `compliance` from
  `answers.json`; this phase has only `design.json`, which carries no `compliance` field).
- A model-bearing `private_beta` or `production` target with no Guardrail is a readiness gap
  (`references/decision-refs/maturity-readiness.md`). Never emit a guardrail ARN the user has not
  created; record the posture as steps, do not fabricate the resources.

## Step 3 — Write the POC under `$RUN_DIR/poc/`

**Multi-unit system decision gate:** The number of `poc/<unit-id>/` directories equals
`design.json.units[].length`. A Temporal system is never one `poc/app/` just because
Temporal orchestrates it — count the units. If `units[]` has MORE THAN ONE unit, the
system is MULTI-UNIT and must create `poc/<unit-id>/` for EACH unit and apply the
per-unit runtime dispatch (below) to each unit's own verdict. This applies to Temporal
systems too — a Temporal system with a `temporal_worker_poll` unit plus Activity-class
units (agent_session / batch / lambda) IS multi-unit, NOT one app. Do NOT collapse it
into a single `poc/app/` via the agentcore 3-F/3-H monolith path; the 3-F/3-H/3a-e
branches are the PER-UNIT shape for an agent_session unit that landed on agentcore,
applied INSIDE that unit's `poc/<unit-id>/` directory — never to the whole system.
Only if there is exactly ONE unit → flat layout (`poc/app/` or the single-unit shape),
and the 3-F/3-H/3a-e agentcore branches apply to that one unit.

**Multi-unit POC structure (>1 unit):** Create `poc/<unit-id>/` per unit and apply the
per-unit runtime dispatch below to EACH unit on its **effective runtime** (its own verdict
under `split`, or the consolidated superset `platform.runtime` under `consolidated` — see
"Effective runtime" below) (AgentCore branches for agent units on agentcore; poc-shapes.md
shapes for the rest). **For each unit, use
THAT unit's model id from Step 2** — the handler/agent code, deploy.sh, and README for
unit `content-review` must use `content-review`'s `model_recommendation`, NOT unit[0]'s.
Then write a top-level `poc/README.md` with the deploy ORDER (providers before consumers),
per-unit `deploy.sh` pointers, and interconnect stubs — env-var wiring only (queue URL /
endpoint URL passed between units), no cross-unit IaC. ONE aggregated cost warning +
typed `deploy` confirmation up front (sum the per-unit warnings); each unit's deploy.sh
keeps its own guardrails.

**Effective runtime (resolve BEFORE dispatch).** For each unit, the runtime the POC deploys
on is its **effective runtime**, NOT necessarily its raw `verdict`:

- If `design.json.platform.mode == "consolidated"`, EVERY unit deploys on the consolidated
  superset `design.json.platform.runtime` (e.g. the user chose "consolidate onto ECS" — all
  units ship on ecs, regardless of each unit's own split verdict). The unit's original
  `verdict` still describes what it would have been on its own (the report shows the
  trade-off), but the POC, deploy.sh, and IaC target the superset runtime.
- Otherwise (`split`), the effective runtime IS the unit's own `verdict` (or co_recommend
  `chosen_runtime`).

**Per-unit runtime dispatch** — dispatch on the **effective runtime** resolved above (not
the raw verdict):

- **`temporal_worker_poll` units** → the "Temporal worker POC" shape in
  `references/decision-refs/poc-shapes.md`, whose BASE shape follows the unit's
  **effective_runtime**: `ecs` → ecs base; `eks` → eks base (kubectl + existing cluster,
  Kubernetes Secret for the connection material, NO Terraform); `serverless_workers` is
  Public Preview and smoke-deploys on the ecs base. The Temporal deltas (smoke worker,
  `poc-smoke-<run_id>` queue, connection env contract) apply on whichever base the
  effective_runtime selected — an EKS-selected worker gets a Kubernetes POC, not ECS Fargate.
- **agentcore** → the AgentCore branches below (3-H / 3-F / 3a–3e), unchanged.
- **batch / ecs / eks / fargate / lambda / lambda_microvms** → load
  `${CLAUDE_PLUGIN_ROOT}/skills/agent-advisor/references/decision-refs/poc-shapes.md`
  and generate EXACTLY the shape specified for the effective runtime (artifacts,
  Terraform create-allowlist, auth modes, smoke path, teardown). **`fargate` uses the
  `## ecs` shape** — ECS-on-Fargate is the ecs shape's launch type (W5/W6 map to fargate;
  the ecs shape already provisions Fargate tasks), so a `fargate` verdict resolves to the
  ecs shape with no separate authoring. The
  deploy.sh guardrails template from 3d applies to every runtime (typed
  `deploy` confirmation, cost warning, env-var parameterization, no
  credentials). The budget guard is **not** part of that shared set: it is
  emitted only by the 3d AgentCore code/container `deploy.sh` and the 3-F
  reuse of it; the other runtimes' scripts create no budget and their READMEs
  do not name `BUDGET_EMAIL`. Steps 2 (model id) and 2.5 (plan.md) already ran and their
  outputs feed the shape. A plan-backed 3-F migration on a container runtime
  ships the user's migrated app in the Dockerfile instead of the hello agent
  — 3-F's file-selection logic applies before containerization.

**For agentcore, BRANCH NEXT** — the POC must implement what the user confirmed and
what the migration plan prescribes, never silently fall back to the generic code path:

1. `deployment_model == "harness"` → **3-H (Harness path)**. The deliverable is the
   declarative Harness project; do NOT make `agent.py` + a container the deploy artifact —
   that is the code path the user did not choose.
2. `deployment_model == "framework_on_runtime"` AND the **3-F trigger** from Step 1 fired
   (plan-backed, `primary_pattern == "framework"`, not mantle/gpt-oss, at least one
   `files_to_modify[]` file exists) → **3-F (Framework migration path)**. The deliverable is
   the USER'S OWN APP with the migration plan's changes applied — generating a fresh
   hello-agent here contradicts the plan the user just approved.
3. Otherwise (`framework_on_runtime` without a usable plan, or absent) → **3a–3e
   (hello-agent code path)**.

### 3-H. Harness path (deployment_model == "harness")

The Harness model is **declarative**: the agent is a configuration (model + system prompt +
tools/Gateway + Memory), not custom serving code. Generate:

1. **`poc/harness.yaml` + `poc/system-prompt.md`** — the deployable agent declaration itself
   (NOT a side artifact), in the AgentCore CLI's harness format (`app/<name>/harness.yaml` in a
   CLI project): `name`, `model.bedrockModelConfig.modelId` = the model id from Step 2,
   `tools: []`, `allowedTools: ["*"]`, session limits from the AgentCore card
   (`maxIterations`, `timeoutSeconds`); the one-line system prompt goes in `system-prompt.md`.
   Write a confirmed `agentcore_services` entry from `confirm.json` only where `harness.yaml`
   has a field for it:
   - `memory` → `memory: { managedMemoryConfiguration: {} }`; when Memory is not confirmed,
     `memory: { disabled: {} }` (the scaffold turns managed memory on).
   - `gateway` → a commented-out `TODO` `remote_mcp` entry under `tools:` for the Gateway's MCP
     URL, which does not exist until a Gateway is deployed (`harness.yaml` has no Gateway block).
   - Every other service, including the four every unit carries (`identity`, `observability`,
     `evaluations`, `optimization`), is **not a `harness.yaml` key**. The CLI's schema rejects
     unknown keys, and `agentcore build` and `agentcore deploy` then fail with `Invalid
     harness.yaml ... Unrecognized key`. Do not write them into the file; list them in the README.

   Mark other external wiring (Gateway targets, KB sources) as `TODO` in the README.
2. **`poc/deploy.sh`** — same guardrails as 3d (cost warning + typed `deploy` confirmation;
   no budget guard, so the Harness README must not name `BUDGET_EMAIL`),
   but the commands are the **Harness CLI flow**, which is DIFFERENT from the code path. The
   AgentCore CLI (`@aws/agentcore`) keeps the project in `agentcore/agentcore.json` and deploys
   it as a CloudFormation stack:
   1. `agentcore create --name "$PROJECT_NAME"` — creates an empty project in
      `./$PROJECT_NAME` (letters and digits only, starts with a letter, at most 23 characters).
      `PROJECT_NAME` defaults to the run-unique name from 3d (**Project name**), never a bare
      `PocAgent`. Skip this step when `./$PROJECT_NAME` already holds `agentcore/agentcore.json`.
   2. `cd "$PROJECT_NAME"`. When `agentcore/agentcore.json` already lists the harness in
      `harnesses[]` (a re-run), the region is fixed by the first run: `agentcore deploy` uses
      the `default` target in `agentcore/aws-targets.json` and ignores `AWS_REGION`. As in the
      3d template, compare that target's `region` with `AWS_REGION` when the file has a
      `default` target, and on a mismatch stop before deploying with an error that names both
      regions. Otherwise (not listed yet), `agentcore add harness --name "$HARNESS_NAME" --model
      '{"provider":"bedrock","modelId":"<MODEL_ID>"}'` — registers the harness and scaffolds
      `app/$HARNESS_NAME/` (harness names: letters, digits, underscores; start with a letter;
      project + target + harness name must fit the 40-character Harness name limit).
   3. Copy the reviewed `../harness.yaml` and `../system-prompt.md` over the scaffolded files in
      `app/$HARNESS_NAME/` (keep `name:` equal to `$HARNESS_NAME`).
   4. `agentcore deploy` (add `--target <name>` for a non-`default` aws-target).

   Do NOT use the retired Python starter toolkit's `configure` / `launch` commands; they do not
   exist in this CLI. Commands and flags here are checked against `@aws/agentcore` 1.0–1.3; if
   `agentcore --version` reports another major version, confirm them with `agentcore <command>
   --help` (or the AWS MCP Server, freshness rule) before writing the script, and say so in the
   README.
3. **`poc/README.md`** — per 3e, plus one line stating this is a declarative Harness
   deployment: "no agent serving code to maintain; the agent is defined by harness.yaml."
4. **No `agent.py`, no Dockerfile** — if a smoke-test client is useful, a short
   `poc/invoke_test.sh` is enough: `agentcore invoke --harness "$HARNESS_NAME" --prompt
   "<prompt>"` run from `./$PROJECT_NAME` (the directory `agentcore create` made), adding
   `--target <name>` when the aws-target is not named `default`.

Then skip 3a–3d and continue at Step 4 (Mode B) or Step 5.

### 3-F. Framework migration path (plan-backed, primary_pattern == "framework")

The POC is the **migrated version of the user's own app** — the migration plan's code
changes applied to their real source, packaged to deploy on AgentCore Runtime. It is a
**disposable deployment-proof**, not the authoritative migration: the user's repo is never
modified; the POC lives entirely under `$RUN_DIR/poc/`.

**3-F.1 — Copy the app.** Copy the repo (`migration_plan_ctx.repo`) into `$RUN_DIR/poc/app/`,
EXCLUDING: `.git/`, `.migration/`, `.agent-advisor/`, `__pycache__/`, `.venv/`/`venv/`,
`node_modules/`, caches, and binary/media files (images, gifs, archives). Unlisted source
files (e.g. `prompts.py`) are copied as-is — imports between files keep working.

**3-F.2 — Apply the plan's changes, minimally.** For each
`code_migration.files_to_modify[]` entry, apply its `changes[]` to the copied file with
these rules:

- **Minimal interpretation** — make the smallest edit that satisfies the change description.
- **Skip optional/phase-2 items** — any change marked "optional", "later", "phase 2", or
  that `services_to_migrate` defers (e.g. "swap in-process memory for the AgentCore Memory
  API later") stays UNAPPLIED; note it in the README under "deferred by design".
- **Drift guard** — if a change references code that is not present in the current file
  (the repo moved since Discover), do NOT guess: leave that change unapplied and add a
  `TODO: plan drift` note at the top of the file and in the README.
- **Adapt mechanically-implied edits** — e.g. if the original splats a settings dict into
  the old client constructor and the new client takes different kwargs, fix the settings
  construction too; removed env vars (per `env_changes.remove`) must not be read anywhere.

**3-F.3 — Entrypoint server (do NOT implement the plan's contract text literally).** The
plan's `agentcore_entrypoint` field (when present) describes intent, not a working design —
UI-framework session handlers (Chainlit/Streamlit/Gradio) are bound to their own server's
session lifecycle and CANNOT be invoked from a plain POST. Build the honest structure
instead:

1. Extract the core LLM-call logic (build messages, invoke the migrated client, windowed
   memory keyed by a session id) from the UI handler into a shared module
   (e.g. `poc/app/core.py`), and have the UI handler call it.
2. Add a separate entrypoint server (e.g. `poc/app/agentcore_app.py`) serving
   `POST /invocations` (`{"prompt": ..., "session_id": ...}` → shared core → response) and
   `GET /ping` (200) — same contract as the 3a template, but calling the user's migrated
   logic instead of raw boto3.
3. The container CMD runs the entrypoint server. The original UI (e.g. `chainlit run
   app.py`) remains **local-dev only** — AgentCore Runtime invokes `/invocations`; it does
   not host a browser UI. Say this explicitly in the README.
   If `agentcore_entrypoint` is absent from the plan, use the standard contract above anyway.

**3-F.4 — Dependencies: follow the repo's own tooling, and keep versions compatible.** Apply
`code_migration.dependency_changes` to the repo's existing manifest (`pyproject.toml` /
`package.json` / `requirements.txt` — whichever the repo uses). Do NOT introduce a second,
parallel manifest. If a lockfile exists (`poetry.lock`, `package-lock.json`, `uv.lock`),
DELETE it from the copy and note in the README that the user must re-lock
(`poetry lock` etc.) — a stale lockfile contradicting the edited manifest is worse than none.

**Version-compatibility guard:** when a change adds a package that constrains a package the
repo pins, update BOTH so they are compatible — do not leave a manifest that cannot resolve.
The common case: `langchain-aws` (the Bedrock LangChain integration) requires
`langchain-core` / `langchain` from the 0.3+ line; a repo pinning `langchain = "^0.1.x"`
(from its OpenAI era) will NOT resolve against `langchain-aws >= 0.2`. Bump the base
`langchain` pin to the range `langchain-aws` needs (verify the exact floor via the
`dependency-conflict-resolution` helper if available, or mark it `TODO: verify langchain /
langchain-aws version compatibility` in the README). The rule generalizes: an added
integration package and the framework it plugs into must share a resolvable version range.

**3-F.5 — Verify what was generated.** Run `python -m py_compile` (or the language's
equivalent syntax check) on every generated/modified source file. Fix syntax errors before
finishing. If dependencies aren't installable locally, note in the README that the compile
check passed but an import-level check needs `poetry install` first. A POC that doesn't
compile is a defect — this step is not optional. **Clean up compile byproducts:**
`py_compile` writes `__pycache__/` next to the sources — delete any `__pycache__/` and
`.pyc` files it created so they are not shipped in the POC.

**3-F.6 — Dockerfile + deploy.sh + README.**

- `Dockerfile`: build from the repo's manifest (e.g. Poetry install), CMD = the entrypoint
  server from 3-F.3.
- `deploy.sh`: the 3d template, but copy the migrated app (including its `Dockerfile`) into
  `app/$AGENT_NAME/` instead of `agent.py` + `pyproject.toml`. A file named `Dockerfile` in that
  folder makes the CLI deploy the runtime as a container build (built in AWS CodeBuild; no local
  Docker needed), so the image's CMD — the 3-F.3 server, NOT `agent.py` — is what runs. Add any
  build step the manifest requires to the Dockerfile.
- `README.md`: per 3e, PLUS, prominently: (a) "This is the migrated version of YOUR app
  (from `<repo>`), generated as a disposable deployment-proof — your original repo was not
  modified"; (b) the list of applied changes and any deferred/drifted ones; (c) "For the
  authoritative in-repo migration (git branch, generated tests, behavior-delta review,
  quality eval), run `/aws-startup-advisor:llm-to-bedrock`" — the POC does not replace it;
  (d) the local-dev note for the original UI.

Then skip 3a–3d and continue at Step 4 (Mode B) or Step 5.

### Code path (deployment_model == "framework_on_runtime", no usable plan) — 3a–3e

Create these files. Keep the agent **minimal but genuinely runnable** — a hello-agent that really
calls the recommended Bedrock model and answers the AgentCore entrypoint contract
(`/invocations` POST + `/ping` GET). Do NOT build scenario-specific business logic in v1.

### 3a. `agent.py` — minimal runnable agent

- Implements the AgentCore entrypoint contract: `POST /invocations` (read prompt from the
  request body, call Bedrock `Converse` with the resolved model id, return the text) and
  `GET /ping` (return 200 for health).
- Uses `boto3` bedrock-runtime. Region from an env var (`AWS_REGION`), no hardcoded creds.
- Include a one-line system prompt and echo the model's reply — enough to prove the loop works.

**Code-path branch (per unit):** read
`design.json.units[<unit-id>].model_recommendation.api_path`. For `mantle_messages`, generate an
`AnthropicBedrockMantle` Messages client. For `runtime_converse`, use the boto3 Converse
template. For `runtime_invoke`, use boto3 InvokeModel with the provider-native body. The
`mantle_openai_chat` and `mantle_openai_responses` paths use their matching OpenAI-compatible
clients. For `runtime_messages`, generate an Anthropic SDK client with
`base_url="https://bedrock-runtime.{region}.amazonaws.com/anthropic"` and a Bedrock bearer token
(string `api_key`). For `runtime_openai_responses` / `runtime_openai_chat`, use the OpenAI SDK
with `base_url="https://bedrock-runtime.{region}.amazonaws.com/openai/v1"` and the CRIS
invocation id. Never branch on one run-wide `migration_path` string.

The template below applies only to `runtime_converse`. Use it verbatim for that path,
substituting `<MODEL_ID>` with the Step 2 invocation ID **for this unit** (or the
`TODO: verify model id` placeholder if the MCP was not called). For the other API paths, keep
the same `/invocations` and `/ping` HTTP wrapper but replace the imports, client construction,
and `run_prompt` implementation with the selected path's client. Do not paste a Converse call
into a Mantle, InvokeModel or Messages/OpenAI-SDK POC. In a multi-unit POC, each unit's agent.py uses THAT unit's
model decision from `design.json.units[<unit-id>].model_recommendation`:

```python
"""Minimal AgentCore POC agent — proves the Bedrock loop works end to end.
Entry contract: POST /invocations (run a prompt), GET /ping (health)."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

import boto3

MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "<MODEL_ID>")
REGION = os.environ.get("AWS_REGION", "us-east-1")
SYSTEM_PROMPT = "You are a helpful assistant running as an AgentCore POC. Be concise."

_bedrock = boto3.client("bedrock-runtime", region_name=REGION)


def run_prompt(prompt: str) -> str:
    resp = _bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
    )
    text = "".join(block["text"] for block in resp["output"]["message"]["content"] if "text" in block)
    stop_reason = resp.get("stopReason", "unknown")
    if not text or stop_reason in ("max_tokens", "model_context_window_exceeded", "guardrail_intervened", "content_filtered", "refusal", "tool_use"):
        raise ValueError(f"No complete text response (stopReason={stop_reason})")
    return text


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ping":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"Healthy"}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path != "/invocations":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or "{}")
        prompt = body.get("prompt", "Say hello from AgentCore.")
        try:
            answer = run_prompt(prompt)
            payload = json.dumps({"response": answer}).encode()
            self.send_response(200)
        except Exception as exc:  # POC: surface the error to the caller
            payload = json.dumps({"error": str(exc)}).encode()
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
```

### 3b. `pyproject.toml`

- The AgentCore CLI reads a direct code deploy's dependencies ONLY from `[project].dependencies`
  in `pyproject.toml` (`requirements.txt` is ignored), and AgentCore starts the code with
  `opentelemetry-instrument`, so `aws-opentelemetry-distro` is required — without it the runtime
  does not start. `agent.py` itself needs only `boto3` (bedrock-runtime); its server is the
  standard library.
- `[tool.agentcore] entrypoint = "agent.py"` tells the CLI to run `agent.py` instead of its
  default `main.py`.
- Pin nothing exotic; keep it a starter. Take the `aws-opentelemetry-distro` range from the
  `app/<runtime>/README.md` that `agentcore add runtime` writes if it differs from this one.

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "poc-agent"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "boto3",
    "aws-opentelemetry-distro ~= 0.21.0",
]

[tool.hatch.build.targets.wheel]
packages = ["."]

[tool.agentcore]
entrypoint = "agent.py"
```

### 3c. Deployment config

- Keep `agent.py` as the entrypoint (via `[tool.agentcore]` above); add a short note that
  AgentCore runs it on its managed Python runtime (direct code deploy — no `Dockerfile` in the
  runtime folder) and expects the `/invocations` + `/ping` contract on port 8080. The CLI
  records the runtime in `agentcore/agentcore.json` (`build: CodeZip`, `entrypoint`,
  `codeLocation: app/<runtime>`) and updates it from the code on each deploy. (Harness
  deployments never reach this section — they follow 3-H, where `harness.yaml` IS the deploy
  artifact.)

### 3d. `deploy.sh` — one-command deploy (generated, NOT executed)

- **Compute-type guard (read design.json first):** when the unit's
  `agentcore_compute_type` is `"instances"`, the standard `agentcore create` / `add runtime` /
  `deploy` flow below builds the **microVMs** shape — which cannot honor the very property
  (>8h session / GPU / instance type) that routed this unit to Instances. Do NOT
  silently ship it as the answer. Ship it as a **functional** POC with an explicit
  banner in deploy.sh and the POC report: "validates agent logic on microVMs; the
  production shape is the Instances compute type (capacity provider — EC2 instance
  types, sessions to 14 days), which this POC does not exercise", plus a next-steps
  block naming the capacity-provider setup (create capacity provider → create runtime
  with compute type Instances → same invoke path). Verify current capacity-provider
  CLI/API usage via the AWS MCP Server before writing that block (freshness rule).
- A bash script that uses the AgentCore CLI (`@aws/agentcore`): `agentcore create --name`
  makes an empty project in `./<project>`, `agentcore add runtime --name --language python
  --environment-variables` registers the runtime and its folder `app/<runtime>/`, the script
  copies `agent.py` + `pyproject.toml` into that folder, and `agentcore deploy` builds and
  deploys the project's CloudFormation stack. Re-running the script finishes an interrupted
  first run and redeploys the same project with the model and region of its first run (see
  **Re-runs** below).
  Do NOT use the retired Python starter toolkit's `configure` / `launch` commands; they do not
  exist in this CLI.
- **Guardrails baked into the script**: at the top, echo a clear warning that running it creates
  real AWS resources in the user's account and may incur cost; require an explicit
  `read -p "Type 'deploy' to continue: "` confirmation before any `agentcore` call.
- Parameterize region + model id via env vars; do NOT embed credentials.
- **Names:** project names are letters and digits only, start with a letter, at most 23
  characters (`^[A-Za-z][A-Za-z0-9]{0,22}$`); runtime and harness names are letters, digits,
  and underscores and start with a letter. No hyphens in any of them. The CLI also checks the
  deployed name `<project>_<target>_<name>`: at most 48 characters for a runtime and 40 for a
  harness, so with the `default` target a 23-character project leaves 16 characters for the
  runtime name and 8 for the harness name.
- **Project name (one CLI project, so one stack, per POC unit and run):** the CLI deploys each
  project as the CloudFormation stack `AgentCore-<project>-<target>`, so two POCs with the same
  project name in one account and region overwrite each other's runtime, and either one's
  teardown deletes the other. Write the default into the generated script in place of
  `PocAgent<RUN_TAG>`: `PocAgent` + the run id with every non-alphanumeric character removed
  (run id `0630-1430` → `PocAgent06301430`); in a multi-unit POC, append a short
  alphanumeric unit suffix (up to 4 characters from the unit id, distinct per unit, e.g.
  `PocAgent06301430Chat`). Cut the result to 23 characters, keeping the unit suffix. Every
  `poc/<unit-id>/deploy.sh` of one run gets a different default; a bare `PocAgent` is never
  the default.
- **Re-runs:** the script creates the project and registers the runtime as separate steps,
  each skipped when already done (`agentcore/agentcore.json` exists; the runtime is in its
  `runtimes[]`), so a re-run after an interrupted first run finishes it. The model and region
  are fixed by the first run: the runtime's environment variables live in `agentcore.json`
  (`envVars`), and the first deploy records the `default` target's region in
  `agentcore/aws-targets.json`. When a re-run asks for a different `BEDROCK_MODEL_ID` or
  `AWS_REGION`, the script stops before deploying and prints the recorded values; it never
  deploys values other than the ones it printed.
- **Generated project tree:** `agentcore create` runs inside `poc/` (or `poc/<unit-id>/`), so the
  CLI project lives at `poc/<project>/` with its own `.git/`, `agentcore/cdk/node_modules/`
  and, after a deploy, `agentcore/cdk/cdk.out/`. These are CLI output, not POC artifacts: the
  POC report (`poc-report.md`, `POC_FILES`) and the Step 5 file list skip them and show only
  `agentcore/agentcore.json`, `agentcore/aws-targets.json` and `app/<name>/` from the project.
- **Budget guard before the first billable call** (this 3d script and its 3-F reuse only; no
  other runtime shape emits it): when `BUDGET_EMAIL` is set, create a
  notification-only monthly cost budget (`BUDGET_LIMIT`, default `50` USD, 80% ACTUAL alert
  to that address) named after the project before `agentcore create`; when it is not set,
  print one warning line that no budget exists and continue. Idempotent: a `DuplicateRecordException`
  from `create-budget` is not an error. Notification-only budgets are free
  (aws.amazon.com/aws-cost-management/aws-budgets/pricing/, read 2026-11-29).
- The commands and flags in the template are checked against `@aws/agentcore` 1.0–1.3. If
  `agentcore --version` reports another major version, confirm them with `agentcore <command>
  --help` (or the AWS MCP Server, freshness rule) before writing the script, and say so in the
  README.

Use this template:

```bash
#!/usr/bin/env bash
set -euo pipefail

# ⚠️  This creates REAL resources in your AWS account and may incur charges.
echo "This will deploy an AgentCore POC to AWS account: $(aws sts get-caller-identity --query Account --output text 2>/dev/null || echo '<not logged in>')"
echo "Region: ${AWS_REGION:-us-east-1}   Model: ${BEDROCK_MODEL_ID:-<MODEL_ID>}"
read -r -p "Type 'deploy' to continue: " CONFIRM
[ "$CONFIRM" = "deploy" ] || { echo "Aborted."; exit 1; }

export AWS_REGION="${AWS_REGION:-us-east-1}"
export BEDROCK_MODEL_ID="${BEDROCK_MODEL_ID:-<MODEL_ID>}"
PROJECT_NAME="${PROJECT_NAME:-PocAgent<RUN_TAG>}"   # run-unique (3d Project name): letters and digits, max 23
AGENT_NAME="${AGENT_NAME:-poc_agent}"      # letters, digits, underscores
[[ "$PROJECT_NAME" =~ ^[A-Za-z][A-Za-z0-9]{0,22}$ ]] || { echo "ERROR: PROJECT_NAME must be letters and digits, start with a letter, at most 23 characters."; exit 1; }

cd "$(dirname "$0")"
PROJECT_SPEC="$PROJECT_NAME"/agentcore/agentcore.json   # the CLI project file
if [ -e "$PROJECT_NAME" ] && [ ! -f "$PROJECT_SPEC" ]; then
  echo "ERROR: ./$PROJECT_NAME exists but is not an AgentCore CLI project. Move it away or set PROJECT_NAME."; exit 1
fi
# Re-run: the model and region are fixed by the first run (envVars in agentcore.json, the
# default target in aws-targets.json). Stop rather than deploy values the banner did not print.
RUNTIME_STATE=new
if [ -f "$PROJECT_SPEC" ]; then
  RUNTIME_STATE="$(cd "$PROJECT_NAME" && node -e '
    const fs = require("fs");
    const read = (f) => JSON.parse(fs.readFileSync(f, "utf8"));
    const rt = (read("agentcore/agentcore.json").runtimes || []).find((r) => r.name === process.argv[1]);
    if (!rt) { console.log("new"); process.exit(0); }
    const env = Object.fromEntries((rt.envVars || []).map((v) => [v.name, v.value]));
    const targets = fs.existsSync("agentcore/aws-targets.json") ? read("agentcore/aws-targets.json") : [];
    const region = (targets.find((t) => t.name === "default") || {}).region || env.AWS_REGION;
    if (env.BEDROCK_MODEL_ID !== process.env.BEDROCK_MODEL_ID || region !== process.env.AWS_REGION) {
      console.error(`ERROR: this project is set up for model ${env.BEDROCK_MODEL_ID} in ${region}, not ${process.env.BEDROCK_MODEL_ID} in ${process.env.AWS_REGION}. Nothing was deployed.`);
      console.error("Re-run with BEDROCK_MODEL_ID and AWS_REGION set to those values, or tear this project down and re-run with a new PROJECT_NAME.");
      process.exit(1);
    }
    console.log("registered");
  ' "$AGENT_NAME")"
fi

# Budget guard: a notification-only monthly cost budget (free) so the first surprise is an email, not an invoice.
if [ -n "${BUDGET_EMAIL:-}" ]; then
  ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
  BUDGET_NAME="$PROJECT_NAME-monthly"
  BUDGET_LIMIT="${BUDGET_LIMIT:-50}"
  BUDGET_ERR="$(mktemp)"
  if aws budgets create-budget --account-id "$ACCOUNT_ID" \
      --budget "{\"BudgetName\":\"$BUDGET_NAME\",\"BudgetType\":\"COST\",\"TimeUnit\":\"MONTHLY\",\"BudgetLimit\":{\"Amount\":\"$BUDGET_LIMIT\",\"Unit\":\"USD\"}}" \
      --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$BUDGET_EMAIL\"}]}]" 2>"$BUDGET_ERR"; then
    echo "Budget $BUDGET_NAME: alerts $BUDGET_EMAIL at 80% of \$$BUDGET_LIMIT/month."
  elif grep -q DuplicateRecordException "$BUDGET_ERR"; then
    echo "Budget $BUDGET_NAME already exists; keeping it."
  else
    cat "$BUDGET_ERR"; echo "Could not create the budget; continuing without one."
  fi
  rm -f "$BUDGET_ERR"
else
  echo "WARNING: BUDGET_EMAIL is not set, so no cost budget guards this deployment. Set BUDGET_EMAIL (and optionally BUDGET_LIMIT, USD) to get an alert at 80% of the monthly limit."
fi

# Each step is skipped when an earlier run already did it, so a re-run finishes an interrupted one.
[ -f "$PROJECT_SPEC" ] || agentcore create --name "$PROJECT_NAME"
cd "$PROJECT_NAME"
if [ "$RUNTIME_STATE" != registered ]; then
  agentcore add runtime --name "$AGENT_NAME" --language python \
    --environment-variables "{\"AWS_REGION\":\"$AWS_REGION\",\"BEDROCK_MODEL_ID\":\"$BEDROCK_MODEL_ID\"}"
fi
cp ../agent.py ../pyproject.toml "app/$AGENT_NAME/"
agentcore deploy

echo "Deployed. Test, from the directory that contains deploy.sh: cd $PROJECT_NAME && agentcore invoke --runtime $AGENT_NAME --payload '{\"prompt\": \"Say hello\"}'"
echo "Tear down (deletes only this project's stack), from the directory that contains deploy.sh: cd $PROJECT_NAME && agentcore remove all --yes && agentcore deploy --yes"
```

### 3e. `README.md` — the POC runbook

Top of file, a prominent notice: **"Running deploy.sh creates real resources in your AWS account
and may incur charges."** Then:

- **Follow the plan:** point to `../plan.md` as the staged deployment plan — the README is the
  runbook for the artifacts; `plan.md` is the sequence to follow.
- **Prerequisites:** AWS credentials configured, target region, Node.js 20.12+ with the
  AgentCore CLI installed (`npm install -g @aws/agentcore`; uninstall the Python
  `bedrock-agentcore-starter-toolkit` first if present — both install an `agentcore` command),
  `uv` (direct code deploy), model access enabled for the resolved Bedrock model.
- **Deploy:** `./deploy.sh` (one command).
- **Test after deploy:** from the project directory (`./<project>`, which `agentcore create`
  made next to `deploy.sh`; from the directory that contains `deploy.sh`, `cd <project>`
  first, as the script's closing lines do), `agentcore invoke --runtime <runtime>
  --payload '{"prompt": "Say hello"}'` (the CLI sends it to `/invocations`), and the expected
  shape of the response (`{"response": "..."}`).
- **Tear down:** so the user doesn't leave resources running — from the project directory
  (`./<project>`, as above),
  `agentcore remove all --yes` (empties `agentcore.json`; code under `app/` is kept) then
  `agentcore deploy --yes` (deletes this project's `AgentCore-<project>-<target>` stack and
  nothing else). Say plainly that this is destructive and permanent for the deployed runtime,
  and that the account-wide `CDKToolkit` bootstrap stack, if `agentcore deploy` created it, is
  left in place because other CDK projects may use it.
- **Cost note:** POC-scale resources are small but non-zero; point to the recommendation doc's
  cost-magnitude section, no dollar figures here. Only when this POC's `deploy.sh` is the 3d
  script (or its 3-F reuse) that reads them: name the `BUDGET_EMAIL` / `BUDGET_LIMIT`
  variables and say that without `BUDGET_EMAIL` no budget is created. A Harness, ECS, EKS,
  Lambda or Batch README names neither variable, because its script creates no budget.

## Step 4 — Mode B: assisted build (ONLY if chosen at Gate 2b)

Execute the generated deployment in the user's account. **Safety contract — every point is
mandatory; no step may be skipped or reordered:**

0. **Deployment-model fidelity gate.** Before touching any tooling, restate what is about to be
   deployed and confirm it matches `confirm.json.deployment_model` and the Step 3 branch taken: a
   Harness POC deploys the declarative `harness.yaml` via the Harness CLI (3-H); a
   framework-migration POC (3-F) deploys the user's migrated app container with the 3-F.3
   entrypoint server as the entrypoint — NOT `agent.py`; a hello-agent POC deploys `agent.py` as a
   direct code deploy. **If the locally available tooling cannot deploy the confirmed model** (e.g.
   the `agentcore` on PATH is the retired Python starter toolkit, which has no Harness support and
   none of the `create` / `add` / `deploy` commands `deploy.sh` uses — `agentcore --version` tells
   them apart), STOP and tell the user explicitly: "Your confirmed deployment model is `<X>`, but
   the installed CLI only supports `<Y>` — deploying `<Y>` would contradict the recommendation."
   Offer: (a) install/use the correct CLI, or (b) knowingly deploy the other model as a loop-proof
   POC, clearly labeled as NOT the recommended deployment model in plan.md, the README, and the
   final brief. Never silently substitute one deployment model for the other.

1. **Identity gate.** Run `aws sts get-caller-identity`. On failure: instruct
   `aws configure` / `aws sso login` (suggest `! aws sso login` to run it in-session) and
   re-check — never proceed unconfirmed. On success show Account / Arn / UserId via
   AskUserQuestion: "This identity will be used to create real, billable resources. Is this
   the intended (non-production) account?" Record the confirmed region and profile once;
   pass them explicitly (`--region`, `--profile`) on every subsequent AWS command.
2. **Command boundary.** Execute ONLY the commands present in the generated `deploy.sh`
   (e.g. `agentcore create`, `agentcore add runtime` / `agentcore add harness`, `agentcore
   deploy`) plus read-only verification calls (`agentcore status`, `/ping` on runtimes that
   expose it, `aws sts get-caller-identity`, describe/list). Anything else — ad-hoc resource
   creation, VPC/network changes, modifying or deleting resources this run did not create —
   is out of bounds.
3. **Per-step confirmation.** Before each resource-creating or billable command: show the
   exact command and its cost implication, and get an explicit yes via AskUserQuestion.
4. **Ledger before create.** Append the intended resource to
   `$RUN_DIR/poc/created-resources.json` BEFORE running its create command
   (`{"type": ..., "name": ..., "region": ..., "status": "pending"}`), then update
   `"status": "created"` after — a crash between create and record must not orphan an
   untracked resource. On the non-AgentCore paths, all resource names carry the run id suffix
   (e.g. `poc-agent-<run_id>`) for idempotency and safe teardown matching. On the AgentCore
   paths (code and Harness), the run id goes in the CLI project name instead: the 3d
   **Project name** default, `PocAgent` + the run id with non-alphanumerics removed (+ a unit
   suffix in a multi-unit POC), at most 23 characters (run id `0630-1430` →
   `PocAgent06301430`), so the project's `AgentCore-<project>-<target>` stack is unique to this
   run and unit; the CLI derives
   the deployed resource names itself — do not promise run-id suffixes on them; record the
   actual names/ARNs and the stack name in the ledger after deploy, and make those the
   teardown match keys.
5. **Teardown script.** Regenerate `$RUN_DIR/poc/cleanup.sh` from the ledger after every
   step. It deletes only ledger-listed resources, verifies each deletion, and reports
   leftovers instead of exiting silently. For an AgentCore project that means running
   `agentcore remove all --yes` then `agentcore deploy --yes` inside THIS run's project
   directory (it deletes only that project's ledger-listed stack), then confirming
   `aws cloudformation describe-stacks --stack-name <stack>` reports the stack gone.
6. **Stop on failure.** Any failed step halts the flow: report what exists (from the
   ledger), point at `cleanup.sh`, and ask the user how to proceed. No automatic retry, no
   automatic rollback without confirmation.
7. **Never disable safety protections** (deletion protection, versioning, backup retention).
8. **Back-propagate verified facts.** After the deploy succeeds, revisit every `TODO: verify`
   in `plan.md`, `README.md`, `deploy.sh`, and `invoke_test.sh` that this run resolved
   empirically (actual CLI commands and flags, invoke payload/target format, teardown
   mechanism) and rewrite those files to state the verified fact instead of the placeholder.
   Scripts must contain the commands that actually succeeded this run — a generated script
   that contradicts the executed deployment is a defect, not a leftover. (`cleanup.sh` is
   already covered by point 5; this point extends the same discipline to the other
   artifacts.)

After the deploy succeeds: run the smoke test from plan.md Stage 4 — `agentcore invoke
--runtime <name> --payload '{"prompt": "..."}'` on the AgentCore code path (the CLI POSTs it to
`/invocations`), or `agentcore invoke --harness <name> --prompt "<prompt>"` on the Harness path
(add `--target <name>` when the aws-target is not named `default`) — show the result, then show
the teardown instructions (`cleanup.sh`) as the LAST message — the user decides whether the POC
stays up.

## Step 4.5 — Generate the HTML POC report (both modes)

Load `references/phases/poc/poc-report.md` and follow it to produce
`$RUN_DIR/poc/poc-report.html` and open it in the browser. Runs for BOTH Mode A and Mode B
(Mode B additionally shows the deployed-resources ledger). Non-blocking — if it fails, log a
warning and continue to Step 5.

## Step 5 — In-chat brief

Point the user first to the **deployment plan** at `$RUN_DIR/plan.md` (idea → **plan** → deploy),
then to the POC files at `$RUN_DIR/poc/`. List the files (the same `POC_FILES` set as the POC
report, so never the CLI project's generated trees) and state plainly:

- The flow is **idea → plan → deploy**: `plan.md` is the staged how-to; `poc/` is the generated
  artifacts; deployment is the user's own action.
- **Mode A:** In Mode A, this advisor generated the files but will **not** deploy them — deployment is the user's
  explicit action via `./deploy.sh`.
- **Mode B:** list created resources from the ledger (`created-resources.json`) and point at `cleanup.sh`.
- What `./deploy.sh` will do and that it creates real, billable resources.
- Any `TODO: verify` placeholders that remain (model id / CLI flags / teardown command) and that
  they should be confirmed against AWS docs before deploying.

## Step 6 — Write state

Set `phases.poc` = completed. The advisor flow is complete.

## Maturity/readiness boundary

A deployable POC proves only the bounded technical hypothesis in `plan.md`; it is **not** private-beta or production launch readiness. Read `design.json.target_maturity`, `readiness`, and release/evaluation gates before writing the plan. The plan and final brief must list unmet controls, deferred runtime verifications, and tier gates as launch blockers. A POC may proceed for learning with those items open, but it must never be presented as authorization to launch beyond the prototype scope.
