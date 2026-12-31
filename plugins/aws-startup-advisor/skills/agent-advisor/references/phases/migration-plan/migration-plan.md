---
_phase: migration-plan
_title: "Migration Plan — gcp-to-aws infrastructure phases and the AI track in bedrock-migration-assessment"
_requires_phase: generate
_input:
  - design.json
  - confirm.json
  - answers.json
_fragments:
  - _id: migration-plan-gcp-constraints
    _trigger: { _when: "gcp-to-aws runs the infrastructure phases (every plan except the AI-only plan of Step -1)" }
    _file: phases/migration-plan/migration-plan-gcp-constraints.md
  - _id: migration-plan-ai-track
    _trigger: { _when: "gcp-to-aws runs the infrastructure phases (the AI track runs in bedrock-migration-assessment as host AGENT_ADVISOR)" }
    _file: phases/migration-plan/migration-plan-ai-track.md
  - _id: migration-plan-ai-only
    _trigger: { _when: "Step -1 found gcp-to-aws not installed and no Google Cloud infrastructure in the repo" }
    _file: phases/migration-plan/migration-plan-ai-only.md
_assemble:
  _file: phases/migration-plan/migration-plan-assemble.md
_produces:
  - { file: migration-plan-injection.json, _when: "the target repo exists (not an idea-only migrate — otherwise migration_plan is not_applicable and the phase stops)" }
_advances_to: poc
_preconditions:
  - _check_phase_completed: generate
    _on_failure: _halt_and_inform
_postconditions:
  - _assert: "unless migration_plan was set not_applicable (idea-only) — migration-plan-injection.json exists and is valid JSON, carrying the translated injected constraints, the advisor rationale, and the absolute repo + migration_dir paths"
    _on_failure: _halt_and_inform
  - _assert: "the inline engine's Generate phase reached HANDOFF_OK (on the AI-only plan, the assessment's Generate) and bedrock-migration-assessment's AI track was accepted through generate as host AGENT_ADVISOR (in the recorded migration_dir, ai-handoff.json records through generate, generation-ai.json exists, and aws-design-ai.json has a non-empty ai_architecture), and migration_plan_ctx {repo, migration_dir} was recorded in .phase-status.json"
    _on_failure: _halt_and_inform
  - _assert: "model contract validation (Step 3.5) is settled — every model-bearing unit's plan output matches the advisor-confirmed model and api_path, or the phase halted with a mismatch that must be resolved by changing Model Recommend inputs and rerunning its deterministic engine; migration-plan never rewrote design.json model decisions"
    _on_failure: _halt_and_inform
---

# Phase: Migration Plan — gcp-to-aws infrastructure phases and the AI track in bedrock-migration-assessment

Reached after Generate when the user confirmed **Gate 1** (offered in generate.md Step 6).
This phase produces a complete migration plan by directly reading and executing
the sibling `gcp-to-aws` skill's phase instruction files for the GCP infrastructure — no Skill
tool call, no turn boundary. The AI track runs in the sibling `bedrock-migration-assessment`
skill in combined mode with host identifier `AGENT_ADVISOR`
(`migration-plan-ai-track.md`), not through gcp-to-aws's own AI handoff. Everything runs inside
the current agent-advisor session, so Steps 5–6 (record artifacts, offer Gate 2) execute in the
same turn without interruption.

gcp-to-aws and bedrock-migration-assessment files are **read-only**: this phase never edits them.

## Path definitions (resolve first, before any other step)

```
$GCP_BASE = ${CLAUDE_PLUGIN_ROOT}/skills/gcp-to-aws
$ADVISOR_BASE = ${CLAUDE_PLUGIN_ROOT}/skills/agent-advisor
```

**If `${CLAUDE_PLUGIN_ROOT}` does not resolve** (a literal `${CLAUDE_PLUGIN_ROOT}` string
showing up in a path error, or some Cursor/Codex/other-agent builds) — this happens under a
single-skill or `npx skills add` install, where there is no shared plugin root at all — fall
back to locating `gcp-to-aws` as a sibling of this skill's own installed directory: this
SKILL.md's own containing folder is named `agent-advisor` under any install layout, so
`gcp-to-aws` — when installed — sits at the same level as that folder:

```
$GCP_BASE = <the directory containing this skill's own "agent-advisor" folder>/gcp-to-aws
$ADVISOR_BASE = <the directory containing this skill's own SKILL.md, named "agent-advisor">
```

These formulas resolve correctly under both layouts: `$GCP_BASE` only depends on `gcp-to-aws`
being installed as a sibling of `agent-advisor`, and `$ADVISOR_BASE` is this skill's own folder —
which install path put them there is irrelevant, only the folder structure matters.

## Step -1 — Engine presence check (capability gate)

This phase is the ONLY place in this skill that reads a **sibling** skill, so it is the only
place that can fail when the skill is deployed on its own. In the full plugin the engine is
always installed. It can be absent in two cases: a standalone bundle that ships this skill and
nothing else, or a partial `npx skills add` install that installed `agent-advisor` without also
installing `gcp-to-aws`.

With `$GCP_BASE` resolved per the section above, check whether
`$GCP_BASE/references/phases/design/design.md` exists. When it does, continue past this step.
When it does not, the plan can still cover the AI workloads, as long as the repo has no Google Cloud
infrastructure to move:

- Resolve `$REPO` with the first two bullets of Step 1 (the recorded `migration_plan_ctx.repo`, or
  the Discover repo, or ask), without creating any directory; an idea-only migrate stops there as
  Step 1 says.
- Run `python3 "$ADVISOR_BASE/scripts/bma-handoff.py" scope "$REPO"`. It needs no gcp-to-aws file
  and never opens secret files. When it prints `"gcp_infrastructure": false` and an empty `unread`,
  load `references/phases/migration-plan/migration-plan-ai-only.md` and follow it instead of every
  step below. When `unread` lists paths, name them, say they could not be checked, and ask whether
  the app runs any Google Cloud infrastructure: on no, load that file; on yes, follow items 1 to 4.
  When it prints `true`, the plan needs gcp-to-aws: name the files in `evidence` and
  follow items 1 to 4. On `repo_not_found`, ask for the repo path again and run `scope` again. On
  any other failure, quote `detail` and follow items 1 to 4.

1. Read-merge-write `$RUN_DIR/.phase-status.json`: set `phases.migration_plan =
   "not_applicable"` AND `migration_plan_unavailable = "engine_absent"`, then advance
   `current_phase` through `_advances_to` (`poc`) in the SAME state write
   (`INTERPRETER.md` § Skill bindings — resolved statuses). The `migration_plan_unavailable`
   marker is what distinguishes "this deployment cannot produce a plan" from "the user declined
   one" — Gate 2 and poc.md both key on it.
2. Tell the user plainly, without blaming them: the full migration plan is produced by the
   `gcp-to-aws` engine, which this deployment does not bundle. Everything through the
   recommendation (runtime verdict, deployment model, service set, model + API path, cost
   magnitude, and the generated documents) is unaffected — only the migration plan stage is
   unavailable here. If they installed via `npx skills add`, tell them to also install
   `gcp-to-aws` (same `--agent`/scope) and restart their agent to get the plan; otherwise point
   them at the `gcp-to-aws` skill in this plugin.
3. **Still offer Gate 2** — a missing plan does not remove the POC. Ask it exactly as Step 6
   below does (same wording, same `phases.poc = "in_progress"` persistence before poc.md loads),
   but say the POC will be **design-backed** (built from `design.json`, labelled "not
   plan-backed") rather than plan-backed. In a non-interactive run take the answer from
   `$RUN_DIR/seed.json`'s `gates.poc` (clarify.md Step 2.5); a seed that omits it declines.
4. **Stop executing this phase.** Do not read any gcp-to-aws file, do not create
   `migration-plan-injection.json`, and do not run any step below. The `_postconditions` above
   are satisfied by the `not_applicable` resolution exactly as they are for an idea-only migrate.

Only continue past this point when the engine is present.

**IMPORTANT — relative path resolution table:** gcp-to-aws
instruction files use several relative path prefixes. Resolve each as follows (the only path
that does NOT go under `$GCP_BASE`is`$MIGRATION_DIR`, which stays under the target repo per Step 1):

| Path prefix in instruction     | Resolves to                                      |
| ------------------------------ | ------------------------------------------------ |
| `references/shared/...`        | `$GCP_BASE/references/shared/...`                |
| `references/design-refs/...`   | `$GCP_BASE/references/design-refs/...`           |
| `references/clustering/...`    | `$GCP_BASE/references/clustering/...`            |
| `references/phases/...`        | `$GCP_BASE/references/phases/...`                |
| `shared/...` (short form)      | `$GCP_BASE/references/shared/...`                |
| `design-refs/...` (short form) | `$GCP_BASE/references/design-refs/...`           |
| `data/...`                     | `$GCP_BASE/data/...` (**not** under references/) |
| `phases/...` (short form)      | `$GCP_BASE/references/phases/...`                |
| `<GCP_BASE>/...`               | `$GCP_BASE/...`                                  |
| `<BMA_BASE>/...`               | the absolute `bma_base` that `HANDOFF probe` prints, where `HANDOFF` is `python3 "$ADVISOR_BASE/scripts/bma-handoff.py"` (`migration-plan-ai-track.md` § Paths); never under `$GCP_BASE` or this skill |

While following a bedrock-migration-assessment file that the AI track loads, its own
`<SKILL_BASE>` and relative `references/...` or `scripts/...` paths resolve under `<BMA_BASE>`,
not under `$GCP_BASE` (`migration-plan-ai-track.md` § Paths).

Examples:

- `shared/pricing-cache.md` → `$GCP_BASE/references/shared/pricing-cache.md`
- `references/vendored/ai/sdk-capability-map.json` → `$GCP_BASE/references/vendored/ai/sdk-capability-map.json`
- `references/clustering/terraform/classification-rules.md` → `$GCP_BASE/references/clustering/terraform/classification-rules.md`

## Step 0 — Update agent-advisor state immediately

Before doing anything else, read-merge-write agent-advisor's `.phase-status.json`:

- `current_phase` = `"migration_plan"`
- `phases.migration_plan` = `"in_progress"`

This must happen **first** so that if the session is interrupted at any point, the advisor
resumes at migration-plan.md rather than at generate.md.

## Step 1 — Resolve the target repo and set $MIGRATION_DIR

Read agent-advisor's `$RUN_DIR/.phase-status.json` before selecting a provider run.

- If it already carries a schema-valid `migration_plan_ctx` object with absolute `repo` and
  `migration_dir` paths, reuse those exact paths on re-entry. Do not derive a directory from
  the current minute, mint another UUID, or rewrite the provider envelope. The one exception is an
  AI-only plan directory, below.
- Otherwise resolve the target repo. If Discover ran (`phases.discover == "completed"`), reuse
  the repo path the user gave then (from `context-notes.md` or `context-signals.json`); otherwise
  ask for it now. Resolve to an absolute path (`$REPO`). If the user has no code (idea-only
  migrate), STOP: tell them a migration plan needs an existing workload, set
  `phases.migration_plan = "not_applicable"`, and continue to the Gate 2 branch in generate.md
  Step 7.
- For a first entry, choose an UNUSED `$REPO/.migration/<MMDD-HHMM>/` directory. If that name
  already exists, choose a collision-suffixed unused directory; never claim or overwrite an
  occupied path. Immediately read-merge-write agent-advisor's state with
  `migration_plan_ctx = {"repo": "<abs $REPO>", "migration_dir": "<abs $MIGRATION_DIR>"}`
  before creating provider state or loading any gcp-to-aws phase. This durable pointer must
  survive interruption and is the sole path selected on every re-entry.

Create `$MIGRATION_DIR` and `.migration/.gitignore` (`*\n!.gitignore`) only after the advisor
pointer is durable. Then inspect `$MIGRATION_DIR/.phase-status.json`:

- Check this first, on this gcp-to-aws path only (not from `migration-plan-ai-only.md`): if the reused
  `migration_dir` has no `.phase-status.json` and is not empty, it is an AI-only plan directory
  (`migration-plan-ai-only.md` never writes this envelope), started or finished before gcp-to-aws
  was installed. Leave it untouched and do not resume it here: handle this as a first entry,
  choosing an unused directory as above, and rewrite `migration_plan_ctx` with it before
  continuing with the new directory's (absent) `.phase-status.json`. Tell the user the new plan
  covers the Google Cloud infrastructure and the AI workloads, and that the AI-only plan stays
  where it was.

- If it exists, validate it before doing anything else. It must parse, satisfy the provider
  state schema, and carry `owning_skill: GCP_TO_AWS` plus `initiated_by: AGENT_ADVISOR`.
  Reuse the envelope unchanged, including `migration_id`, `run_id`, `current_phase`, and the
  complete phase map. A mismatch or invalid state is an occupied-directory conflict: halt and
  inform rather than overwriting it. **This completes provider initialization:** continue to
  Step 2 without executing the no-state creation branch below.
- If it does not exist, require the selected directory to be otherwise empty. **Only in this
  no-state branch**, mint a fresh `run_id` with `uuidgen` (or an equivalent random UUID source)
  and write one schema-valid provider
state envelope (this write belongs only to the no-state branch):

```json
{
  "migration_id": "[selected $MIGRATION_DIR directory name, including any collision suffix]",
  "run_id": "[fresh random UUID from uuidgen]",
  "owning_skill": "GCP_TO_AWS",
  "last_updated": "[ISO 8601 timestamp]",
  "current_phase": "discover",
  "initiated_by": "AGENT_ADVISOR",
  "phases": {
    "discover": "in_progress",
    "clarify": "pending",
    "design": "pending",
    "estimate": "pending",
    "workshop": "pending",
    "generate": "pending",
    "feedback": "pending"
  }
}
```

This durable origin signal suppresses standalone migration promotions that do not apply to
agent-advisor's AI-only planning engine, while leaving a normal, resume-routable GCP state if
the session is interrupted. GCP Discover reuses this initialized envelope without recreating
it or changing `migration_id` or `run_id`. All gcp-to-aws artifacts are written here.

## Step 2 — Assemble the injection context

Read ALL of: `$RUN_DIR/answers.json`, `$RUN_DIR/design.json`, `$RUN_DIR/confirm.json`, and
`$RUN_DIR/handoff-summary.md`. If `handoff-summary.md` does not exist (build_deploy path),
write it first by following `references/handoff/handoff-migration.md` Step 1, then return.

**`answers.json` is nested:** shape is `{"entry_point": "...", "answers": {...}}`.
Every answer key is read from the inner `answers` object.

Build the injection context — this is carried forward into every gcp-to-aws phase execution
as the set of already-determined constraints. Translate per this table (never inject `unknown`).
The translated constraint fields derive from the PRIMARY unit (`answers.json.primary_unit`) —
consistent with design.json's legacy mirror; gcp's existing consumption is unchanged:

| Source                                                                             | Inject as (gcp-to-aws field)                | Translation                                                                    |
| ---------------------------------------------------------------------------------- | ------------------------------------------- | ------------------------------------------------------------------------------ |
| `design.json.deployment_model == "harness"`                                        | `ai_constraints.agentic.migration_approach` | `"harness"`                                                                    |
| `deployment_model == "framework_on_runtime"` AND `.answers.framework == "strands"` | same                                        | `"strands"`                                                                    |
| `deployment_model == "framework_on_runtime"` (langgraph/crewai/custom)             | same                                        | `"retarget"`                                                                   |
| winning runtime NOT agentcore (ecs/eks/lambda/lambda_microvms/batch/fargate)       | same                                        | `"retarget"` + compute note                                                    |
| `.answers.memory_needs`                                                            | `ai_constraints.agentic.memory_requirement` | `cross_session`→`"cross_session"`, `session_only`→`"session"`, `none`→`"none"` |
| `.answers.session_duration`                                                        | `ai_constraints.agentic.task_duration`      | `under_30min`→`"medium"`, `30min_to_8hr`→`"long"`, `over_8hr`→`"very_long"` (legacy `under_15min`→`"medium"`, `15min_to_8hr`→`"long"`)    |
| `.answers.region` — only when a **specific** region was named                      | `design_constraints.target_region`          | pass through; bare single/multi/global → do not inject                         |
| `ai_constraints.agentic.incremental_migration`                                     | —                                           | never injected                                                                 |

**Non-AgentCore verdicts:** inject `migration_approach: "retarget"` and add a note:
"Compute target is `<runtime>` per agent-advisor scoring — do not recommend AgentCore
Runtime as the compute layer."

**Consolidated platform overrides the top-level approach.** The table above reads the
top-level legacy mirror (the PRIMARY unit's fields). When `design.json.platform.mode ==
"consolidated"`, the whole system deploys on `platform.runtime` (the superset), NOT the
primary unit's own verdict/deployment_model. So when consolidated:

- Derive `migration_approach` from `platform.runtime`, not the primary unit's
  `deployment_model`: any non-AgentCore superset (`ecs` / `eks` / `lambda` / `lambda_microvms`)
  → `"retarget"` + the compute note ("Compute target is `<platform.runtime>` for ALL units per
  the consolidation decision — do not recommend AgentCore Runtime"). Only inject
  `"harness"`/`"strands"` when the superset is itself AgentCore (rare — consolidation is usually
  onto ECS/EKS). The rule is: harness/strands ONLY when `platform.runtime == "agentcore"`, else
  retarget — so a primary unit that scored AgentCore never leaks harness into a Lambda/MicroVMs
  consolidation.
- The AgentCore endpoint/services note follows `platform.runtime`, NOT the primary unit's raw
  verdict: inject it ONLY when `platform.runtime == "agentcore"` (a consolidation onto AgentCore
  — still tell the engine to implement `POST /invocations` + `GET /ping` and the confirmed
  services). When the superset is NOT AgentCore (ecs/eks/lambda/lambda_microvms), do NOT inject
  the AgentCore note even if the primary unit scored AgentCore — its AgentCore services do not
  apply on the superset. (Split mode is unchanged: the note follows each unit's own runtime.)

This keeps the top-level injection consistent with the per-unit rows (which already use each
unit's `effective_runtime` as `target_runtime`) and with what the POC actually deploys.

**AgentCore endpoint note — PER UNIT, keyed on each unit's `effective_runtime`:** attach the
deployment-target note to EVERY unit whose `effective_runtime == "agentcore"`, NOT just the
primary/winning unit. (This is a serving requirement of the target runtime, NOT a
migration-approach constraint — it does not conflict with `retarget`.) The note text: "The app
will be deployed on AgentCore Runtime, which invokes it via `POST /invocations` and health-checks
it via `GET /ping`. The Design phase's `code_migration` output should account for exposing these
entrypoints alongside the app's existing interface." Because gcp-to-aws has no per-unit schema
field for this, carry it inline on that unit's row (an `endpoint_contract` string on the row, or
appended to the row's context) — do NOT collapse it to a single top-level note keyed on the
primary. So in a split system with primary=Lambda + a secondary AgentCore unit, the AgentCore
unit STILL gets the `/invocations`+`/ping` note while the Lambda unit does not; under a
consolidation the note appears iff `platform.runtime == "agentcore"` (every unit's
effective_runtime is then agentcore). The POC phase tolerates the note's absence from
`aws-design-ai.json` and applies the standard AgentCore contract regardless.

Inject the FULL unit set: for each `design.json.units[]` entry, one AI-architecture
input row — using `unit.effective_runtime` as `target_runtime` (Design already resolved it:
platform.runtime when consolidated, else the unit's resolved verdict — never `co_recommend`),
`unit.model_recommendation` (→ model), and `unit.agentcore_services` (→ services).

**`deployment_model` MUST be consistent with `target_runtime`, not carried raw.** A raw
`deployment_model: "harness"` comes from an AgentCore verdict; if the unit's effective runtime
is NOT agentcore (e.g. consolidated onto ECS, or a co_recommend pick that landed on Lambda),
`harness` is meaningless there. Rule: inject `deployment_model` only when `target_runtime ==
"agentcore"`; otherwise inject `"framework_on_runtime"` (the code runs as-is on the container/
function runtime — a container image or zip, no Harness). Never emit `target_runtime: ecs`
with `deployment_model: harness`.

The unit's raw `verdict` still rides along in `raw_verdict` so the report can show what
consolidation traded away. Each row also carries `"evidence": "<path>"` from the matching
`context-signals.json.units[]` entry (matched by `unit.id`) — this is the correlation key
that enables Tier 2 alignment (evidence paths are how gcp workloads are joined to units).
The platform block rides along (`consolidated`/`split`, interconnect).
gcp-to-aws still runs ONCE for the whole system — units are inputs to its AI-architecture
sections, not separate engine runs. Single unit: identical to today's injection plus the
one-row table.

Write the injection context to `$RUN_DIR/migration-plan-injection.json`:

```json
{
  "injected_constraints": {/* the translated fields above */},
  "deployment_target_note": "<system-level AgentCore entrypoint note: set only when platform.runtime==agentcore (consolidation onto AgentCore); null otherwise. Per-unit AgentCore units carry their own note in units[].endpoint_contract — do NOT rely on this top-level field for a split system's secondary AgentCore unit>",
  "units": [
    {
      "unit_id": "<from design.json.units[].id>",
      "workload_class": "<from unit.workload_class>",
      "target_runtime": "<effective runtime: platform.runtime when platform.mode==consolidated, else unit.verdict>",
      "raw_verdict": "<from unit.verdict — the split-mode verdict, for report trade-off display>",
      "deployment_model": "<unit.deployment_model when target_runtime==agentcore, else 'framework_on_runtime'>",
      "endpoint_contract": "<the POST /invocations + GET /ping note when target_runtime==agentcore, else null — PER UNIT, so a secondary AgentCore unit in a split system still carries it>",
      "model": "<from unit.model_recommendation.model>",
      "api_path": "<from unit.model_recommendation.api_path>",
      "invocation_model_id": "<from unit.model_recommendation.invocation_model_id; null until resolved>",
      "mantle_selector": "<from unit.model_recommendation.mantle_selector; null on every runtime_* path>",
      "mantle_requirement": "<the unit's mantle_requirement object from handoff-summary.md Step 1 — { workload_id, selector, source, evidence?, region? }; null on every runtime_* path>",
      "source": "<from unit.model_recommendation.source>",
      "services": "<from unit.agentcore_services[]>",
      "evidence": "<from context-signals.json.units[].evidence, matched by unit.id>"
    }
  ],
  "platform": {
    "mode": "<from design.json.platform.mode>",
    "interconnect": "<from design.json.platform.interconnect>"
  },
  "advisor_rationale": "<top 3 scoring signals from handoff-summary.md>",
  "repo": "<abs $REPO>",
  "migration_dir": "<abs $MIGRATION_DIR>"
}
```

**Suppression is best-effort:** gcp-to-aws's Clarify may still ask questions whose answers
were injected — present the injected value as the pre-selected default so the user can
confirm with one keypress.

## Step 2.5 — Load global constraints

Read `references/phases/migration-plan/migration-plan-gcp-constraints.md` and follow everything in it
for the duration of this phase. It covers: design principles (dev sizing, no human costs,
re-platform default, BigQuery gate), context loading budget, conditional file table,
and feedback sidebar auto-skip.

## Step 2.6 — Load the AI track

Read `references/phases/migration-plan/migration-plan-ai-track.md` and follow it for the
duration of this phase. It runs the AI workloads in bedrock-migration-assessment as host
`AGENT_ADVISOR` and replaces gcp-to-aws's `references/shared/ai-handoff.md`, which this phase
never loads.

## Step 3 — Announce the transition

Tell the user:

> "I'm now generating the full migration plan. I'll run the migration analysis directly
> (Discover → Clarify → Design → Estimate → Generate) in this same session, with the AI
> workloads designed and priced by the Bedrock migration assessment, so your
> runtime and deployment choices carry over — you won't be asked those again. It may ask
> a few additional questions that weren't covered above, such as monthly AI spend and
> migration priority."

## Step 4 — Execute gcp-to-aws phases in order

Execute each phase by reading its instruction file and following it **exactly** as if it
were loaded by gcp-to-aws's own state machine. The path rule from the header applies: all
relative references in those files resolve from `$GCP_BASE`.

**Two separate state files — do NOT mix them up:**

- `$MIGRATION_DIR/.phase-status.json` — gcp-to-aws's own state. migration-plan.md
  creates its initial delegated envelope in Step 1. Discover reuses that envelope, and
  each gcp-to-aws phase thereafter reads and advances it per its own protocol; do not
  recreate it or perform extra provider-state writes from migration-plan.md.
- `$RUN_DIR/.phase-status.json` — agent-advisor's state. Already set to
  `current_phase = "migration_plan"` in Step 0 and NOT touched again until Step 5.
  gcp-to-aws's files never read or write this file (they only know about `$MIGRATION_DIR`).

This separation is what keeps the two state machines independent. After each phase's
`HANDOFF_OK`, simply proceed to the next phase — no extra state writes needed. The AI track
keeps its own state in `$MIGRATION_DIR/ai-handoff.json` and the assessment's `$BMA_DIR`
(`migration-plan-ai-track.md`); never write either by hand.

**The AI track is not gcp-to-aws's.** Wherever a phase file below says to load
`references/shared/ai-handoff.md`, do not load it: run the matching step of
`migration-plan-ai-track.md` for that phase instead, and run the rest of the phase file as written.

### Phase A — Discover

Read and execute: `$GCP_BASE/references/phases/discover/discover.md`

Key behaviors:

- `$MIGRATION_DIR` is already created (Step 1) with a schema-valid `.phase-status.json`
  envelope containing `owning_skill: GCP_TO_AWS`, `initiated_by: AGENT_ADVISOR`,
  `current_phase: discover`, and `phases.discover: in_progress` → treat it as an already
  initialized delegated run (skip the resume/fresh/cancel prompt), reuse it without changing
  `migration_id` or `run_id`, and suppress the standalone migration-credit notice
- if interruption occurs, normal GCP Resume uses `current_phase: discover` and the phase map
  to route back here
- Injection context is NOT applied at this stage; it's carried as live context for Clarify
- On `HANDOFF_OK`: `ai-workload-profile.json` (and/or IaC artifacts) present in `$MIGRATION_DIR`;
  then run the AI track's Steps 1 to 3 once (`migration-plan-ai-track.md`)

### Phase B — Clarify

First take `migration-plan-ai-track.md` § Before each phase; it can stop the phase.

Read and execute: `$GCP_BASE/references/phases/clarify/clarify.md`
(its Step 3 AI handoff is replaced by `migration-plan-ai-track.md` Step 4 with `<phase>` `clarify`, so the
assessment asks the AI questions as host `AGENT_ADVISOR`)

Key behavior — apply injection context:
When Clarify asks a question whose answer is already in the injection context (Step 2),
treat it as extracted (`chosen_by: "extracted"`) and do NOT re-ask it — present it in the
detection summary as pre-filled. Only ask what remains (typically: monthly AI spend, migration
priority, cross-cloud preference).

Also inject `design_constraints.target_region` into `preferences.json` directly when a
specific region was named (mark `chosen_by: "extracted"`). On an AI-only run there is no
gcp-to-aws `preferences.json` before the handoff: when the assessment's Clarify asks for the
region, present the injected region as the pre-selected answer.

The `ai_constraints.agentic.*` rows of the injection table have no reader any more: the
assessment's Clarify has no agentic questions and its Design writes `agentic_design:
"undecided"`. `design.json` stays the authority for the runtime and deployment model (Step 3.5
and Step 5's verdict check).

On `HANDOFF_OK`: `preferences.json` present in `$MIGRATION_DIR`.

### Phase C — Design

First take `migration-plan-ai-track.md` § Before each phase; it can stop the phase.

Read and execute: `$GCP_BASE/references/phases/design/design.md`
(its AI route is replaced by `migration-plan-ai-track.md` Step 4 with `<phase>` `design`: the assessment designs
the AI workloads and `accept` copies its `aws-design-ai.json`)

**Key behavior — unit correlation (multi-unit runs only):**

After Design reaches HANDOFF_OK and `aws-design-ai.json` is in `$MIGRATION_DIR`,
YOU (the advisor's migration-plan interpreter) annotate each design_block with advisor
unit context — this is a post-write annotation of the artifact FILE; gcp's instructions
are not modified and gcp never sees this step:

1. Read `aws-design-ai.json` → `design_blocks[]` (the per-workload design output)
2. For each design_block, find the `workloads[]` row with the same `workload_id` in `$MIGRATION_DIR/ai-workload-profile.neutral.json` (the profile the assessment designed), and match that row's `call_sites[].file` paths against the injected units' `evidence` fields (from Step 2). A profile without `workloads[]` (schema 1.0) gives no match
3. If a match is found (any source path overlaps with evidence): ANNOTATE the design_block with ADDITIVE keys:
   - `"advisor_unit": "<unit_id>"`
   - `"advisor_target_runtime": "<target_runtime>"`
   - For non-agent units: `"advisor_compute_note": "compute layer fixed to <target_runtime> per agent-advisor (rule cited in design.json); do not re-map"`
4. If no match is found (no evidence overlap): annotate `"advisor_unit": null` — visible, not guessed. Because the assessment's Design does not read the injection, a model-bearing block with `"advisor_unit": null` carries a model no advisor unit confirmed: Step 3.5 treats it as a mismatch under its item 2
5. When agent-class units have DIFFERING migration approaches (multiple agent units with different `deployment_model` values), record on the non-primary unit's block:
   `"advisor_approach_note": "this unit's approach is <deployment_model> per advisor; the plan's code_migration follows the primary unit — see Tier-1 proposal"`

**Additive-only rule:** These annotations are purely ADDITIVE — never modify or remove any gcp-written fields. gcp's own validation checklists must keep passing.

### Step 3.5 — Validate the advisor model/path contract (advisor wins)

For every matched, model-bearing unit, compare the plan's model and migration path with
that unit's `design.json` model contract, including its separate `invocation_model_id`.
In a multi-unit run, a model-bearing design block that matched no unit (Phase C step 4) fails
this check under item 2.
bedrock-migration-assessment chooses the plan's models without reading the injection, so this
check is where the advisor contract is enforced. The plan represents each advisor `api_path` with the `migration_path` / `required_client_api`
vocabulary of `references/vendored/ai/bedrock-endpoint-policy.md` on the matched model row:

| Advisor `api_path` | GCP `migration_path` | `required_client_api` | Notes |
| --- | --- | --- | --- |
| `runtime_openai_responses` | `runtime_openai_cris` | `responses` | `aws_model_id` = advisor `invocation_model_id` (CRIS id) |
| `runtime_openai_chat` | `runtime_openai_cris` | `chat_completions` | same |
| `runtime_converse` on a proprietary GPT model (`openai.gpt-6*`, `openai.gpt-5.6-*`, `openai.gpt-5.5`, `openai.gpt-5.4`) | `runtime_openai_cris` | `converse` | same; `runtime_converse` on a Claude or open-weight model keeps the exact comparison |
| `runtime_messages` | `runtime_messages` | `messages` | `aws_model_id` = advisor `invocation_model_id` |
| `mantle_openai_responses` / `mantle_openai_chat` / `mantle_messages` | the same path name | `responses` / `chat_completions` / `messages` | `bedrock_models[].mantle_selector` and `bedrock_models[].mantle_requirement` (`handoff-migration.md` Step 1 shape) copied verbatim from `units[].mantle_selector` / `units[].mantle_requirement` in `migration-plan-injection.json` (the saved handoff), never from live conversation context; an injection unit on a `mantle_*` path whose `mantle_selector` is null is a mismatch (only a legacy contract written before the field existed keeps the exact model/path comparison) |

Every `runtime_*` row carries the `endpoint_assumption` sentence of
`references/vendored/ai/schema-design-aws-ai.md` with the advisor `unit_id` as `<workload_id>` and
no `mantle_requirement`; a `mantle_*` row's `mantle_requirement` is not part of the comparison
below. The advisor side of both Mantle fields comes from the injection file written in Step 2,
so a `mantle_*` unit whose injection entry lacks `mantle_selector` cannot validate: fix the
handoff (rerun Model Recommend and the handoff) rather than typing the selector into Design.

An absent `runtime_api` on a legacy runtime plan means Converse; an explicit Chat/Responses
choice is not equivalent. Do not replace a confirmed Global profile with US Geo or strip an ARN.
Read each matched model row's `migration_path` and `required_client_api`; use legacy `runtime_api` and the `code_migration`
defaults only for a single-unit legacy plan. A secondary unit must not inherit the primary's
API or invocation profile. Missing per-unit data is a mismatch (item 2 below).

Pass the resolved per-model API to `runtime_api` below and the row's `mantle_selector` (when
present) to `mantle_selector`. A current Design plan with no explicit API defaults to Responses
and cannot satisfy an advisor Converse decision.

Use this comparison for each unit (including the single-unit case). It separates logical model
identity from the invocation identifier while preserving the existing exact comparison for other paths:

```python
_RUNTIME_OPENAI = {"runtime_openai_responses": "responses",
                   "runtime_openai_chat": "chat_completions",
                   "runtime_converse": "converse"}
# Proprietary GPT models reach bedrock-runtime through CRIS ids (open-weight gpt-oss keeps
# the exact comparison below).
_PROPRIETARY_GPT = ("openai.gpt-6", "openai.gpt-5.6-", "openai.gpt-5.5", "openai.gpt-5.4")


def matches_advisor_model(advisor, plan_model, migration_path, runtime_api=None,
                          mantle_selector=None):
    model = advisor["model"]
    path = advisor["api_path"]
    proprietary = model.startswith(_PROPRIETARY_GPT)
    invocation = advisor.get("invocation_model_id")
    if path in _RUNTIME_OPENAI and proprietary:
        if not invocation:
            return False
        profile_id = invocation.rsplit("/", 1)[-1]
        logical_model = (profile_id.split(".", 1)[1]
                         if profile_id.startswith(("us.", "in.", "us-gov.", "global."))
                         else profile_id)
        resolved_api = runtime_api or ("converse" if path == "runtime_converse" else None)
        return (logical_model == model and plan_model == invocation
                and migration_path == "runtime_openai_cris"
                and resolved_api == _RUNTIME_OPENAI[path])
    if path == "runtime_messages":
        return (bool(invocation) and plan_model == invocation
                and migration_path == "runtime_messages"
                and (runtime_api or "messages") == "messages")
    if path.startswith("mantle_"):
        selector = advisor.get("mantle_selector")
        if "mantle_selector" in advisor and selector is None:
            return False  # a Mantle contract without a selector never validates
        return (plan_model == model and migration_path == path
                and mantle_selector == selector)
    return plan_model == model and migration_path == advisor["api_path"]
```

1. If the comparison matches, annotate the design block with
   `"advisor_model_contract": "validated"` and continue.
2. If model, API or invocation profile differs (or the required profile is unresolved),
   do not rewrite `design.json`, the recommendation, or the report.
   Record the proposed value and rationale in the design block as
   `plan_model_mismatch`, then STOP with `_halt_and_inform`. Tell the user which requirement or
   account/region probe caused the mismatch. Resolution MUST return to Model Recommend, update
   `model-recommendation-input.json`, rerun `model_recommendation.py`, and reconfirm the new
   result. A migration engine is a consumer of the advisor contract, not a second selector.
   Because the assessment's Design does not read the injection, the retry is a choice the user
   makes, never a loop: (a) reconfirm Model Recommend on the plan's model, then run Step 3.5
   again; (b) change the assessment's answers (its Clarify Q5 current model or Q2 priority) and
   run its Design again through `migration-plan-ai-track.md` Step 4; or (c) end here. For a block with
   `"advisor_unit": null`, offer only (c): neither (a) nor (b) changes its call sites, so it
   would fail again. On (c), or when (b) produces
   the same mismatch, stop with `_halt_and_inform` and follow § Failure handling: the
   mismatch is recorded on the design block and the advisor's `design.json` stays the
   recommendation.
3. A live probe may invalidate availability, but it still does not authorize silent
   substitution. Probe failure blocks runnable implementation claims. Resolve credentials,
   IAM, profile ID, region, or model access first; return to Model Recommend only when the
   accepted requirement, model, path, or profile must change.

**Single-unit runs:** SKIP the unit-correlation overlay above (steps 1–5) — the collapse
invariant means zero annotation behavior change when there's only one unit. Step 3.5 contract
validation still applies to that one unit.

On `HANDOFF_OK`: `aws-design-ai.json` (and/or other design artifacts) present, with unit annotations when multi-unit.

### Phase D — Estimate

First take `migration-plan-ai-track.md` § Before each phase; it can stop the phase.

Read and execute: `$GCP_BASE/references/phases/estimate/estimate.md`
(its AI route is replaced by `migration-plan-ai-track.md` Step 4 with `<phase>` `estimate`)

On `HANDOFF_OK`: `estimation-ai.json` (and/or other estimate artifacts) present.

### Phase E — Generate

First take `migration-plan-ai-track.md` § Before each phase; it can stop the phase.

Read and execute: `$GCP_BASE/references/phases/generate/generate.md`
(its AI route is replaced by `migration-plan-ai-track.md` Step 4 with `<phase>` `generate`; `accept` copies
`generation-ai.json` and its `ai-migration/` files)

**Context firewall (important — gcp-to-aws is read-only and owns its own output).** Every
artifact this phase produces — including `migration-report.html` — is rendered ENTIRELY by
gcp-to-aws's own generator templates, exactly as if gcp-to-aws ran standalone. Do NOT apply
agent-advisor's `references/report-shell.md` (its `.doc-head`, `--ink` tokens, numbered
document sections, unit cards, etc.) to any gcp artifact. The v3 document shell is for
agent-advisor's OWN `recommendation-report.html` only; `migration-report.html` must keep
gcp-to-aws's native layout (its "GCP to AWS Migration Assessment" header, Executive Summary,
verdict badge, Appendix A–G). If the advisor shell is still in your context from this run's
earlier Generate, discard it here — follow gcp's report instructions verbatim.

The MIGRATION_GUIDE's AI sections carry the unit annotations through: each annotated
workload section names its `advisor_unit` and target runtime (from the design_blocks[]
annotations in Phase C).

**Skip the Feedback phase** — feedback is optional user telemetry and produces no data
artifacts needed by the POC. After generate's `HANDOFF_OK`, go directly to Step 5 below
— do NOT load `$GCP_BASE/references/phases/feedback/feedback.md`.

On `HANDOFF_OK`: `generation-ai.json` + `MIGRATION_GUIDE.md` + `README.md` + artifact
files present in `$MIGRATION_DIR`.

## Step 5 — Record context and validate artifacts

Read-merge-write `$RUN_DIR/.phase-status.json`:

- `phases.migration_plan` = `"completed"`
- preserve the existing `migration_plan_ctx` unchanged; it was persisted before provider
  initialization in Step 1 and is the durable resume pointer

Verify that `$MIGRATION_DIR/ai-handoff.json`'s `through` is `generate`, that
`generation-ai.json` exists, and that `aws-design-ai.json` has a non-empty `ai_architecture`.
If any fails → the AI track did not finish Generate; show the error, set
`phases.migration_plan = "in_progress"`, and stop. On re-entry, even when gcp-to-aws's Generate
is already complete, take `migration-plan-ai-track.md` § Before each phase and run its Step 4
with `<phase>` `generate`, then run this step again.
`estimation-ai.json` may be absent on some routes — note it, don't fail.

**Verdict check:** if agent-advisor's winning runtime is NOT agentcore but the produced
plan centers AgentCore as the compute layer, surface the disagreement explicitly: show
both choices, state that agent-advisor's deterministic scoring is authoritative, and let
the user decide.

## Step 5.5 — Regenerate the architecture diagram (plan-backed)

The diagram written during Generate is the generic Path 1 selection diagram — it does not
show the app's real components. Now that `aws-design-ai.json` exists, re-generate it as the
**Path 2 plan-backed app architecture**: load `references/diagram/build-diagram.md` and
follow its **Path 2**, overwrite `$RUN_DIR/diagram.md`, and re-embed the new diagram into
Section 4 of `$RUN_DIR/recommendation.md` (replacing the Path 1 diagram). If an HTML report
was already generated, note that it will show the updated diagram only if regenerated — it
is acceptable to leave the HTML report's diagram as-is (it links to recommendation.md for
the authoritative version).

## Step 5.6 — Inject the help banner into the migration report (post-process)

gcp-to-aws's Generate produces `$MIGRATION_DIR/migration-report.html` in gcp-to-aws's OWN
native format (see the Context firewall in Phase E — do not restyle it). gcp-to-aws is
read-only, so do NOT edit its report generator. This step is a SURGICAL, ADDITIVE-ONLY
post-process of the OUTPUT file — inject ONLY the help banner, change NOTHING else:
load `references/report-help-banner.md` and check its `banner_status` FIRST. **While
`banner_status` reads `SUPPRESSED` (current state — the support page is not launched), SKIP
this injection entirely: inject NO CSS and NO HTML, leave `migration-report.html` untouched.**
Only when it reads `LIVE` do the following: if `migration-report.html` exists, inject the
banner's CSS rules before `</style>` (or add a new `<style>` before `</head>` if none) and
the banner's HTML block at the TOP — right after the opening `<body>` / the report's header,
before the first content block, substituting `{{ HELP_URL }}`. Do NOT touch the report's
existing markup, sections, classes, or CSS tokens — the banner is a self-contained addition.
This gives the migration report the same top-of-page "Need help?" CTA as the recommendation
and POC reports, without touching gcp-to-aws or its layout. If the file doesn't exist (report
generation was skipped), skip this step silently.

## Step 6 — Offer Gate 2 (immediately after gcp-to-aws Generate's own summary)

gcp-to-aws's `generate.md` already outputs a full structured summary (artifacts produced,
timelines, risks, TODOs, next steps) — that IS the plan summary. Do not re-summarize it.

Immediately after that summary, add ONE follow-up message that contains:

1. The recommendation one-liner: "Recommendation: `<runtime>` + `<deployment model>`, model `<model>`"
2. Gate 2 via AskUserQuestion:

> "Do you want a deployable proof-of-concept for this recommendation? I'll generate the
> agent code, deployment plan, and scripts."
>
> - **Yes** → set `phases.poc = "in_progress"`, load `references/phases/poc/poc.md`
> - **No** → set `phases.poc = "skipped"` — flow complete

Gate 2 is asked for the primary unit's `effective_runtime` (agentcore / ecs / eks / lambda /
lambda_microvms — the primary is always an agent unit per Clarify's scope gate). Each non-primary
unit still gets its own POC per poc.md Step 3 dispatch, whose shape follows that unit's
effective_runtime (incl. batch / fargate / serverless_workers).

## Failure handling

If any phase fails mid-execution (error in a tool call, user aborts): keep all previously
written artifacts, set `phases.migration_plan = "in_progress"` (resumable — re-entering
this phase checks `$MIGRATION_DIR/.phase-status.json` and resumes from the last completed
phase). Then, by entry point:

- `build_deploy`: offer Gate 2 with the fallback clearly labeled — POC from `design.json`
  only, not plan-backed.
- `migrate`: no fallback POC. Offer to resume the migration plan later, or end with
  Stage 1 outputs + `handoff-summary.md`.
