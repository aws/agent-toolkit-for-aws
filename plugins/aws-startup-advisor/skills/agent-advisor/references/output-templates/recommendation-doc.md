<!-- recommendation-doc.md — fill all sections; business summary first, technical detail after -->

# AWS Agent Architecture Recommendation

## 1. Executive summary

<2–3 plain-language sentences: recommended runtime + why, for a non-technical reader.>

## 2. Your profile

`<bulleted summary of the answers that drove the decision; each answer carries provenance (wizard defaults vs user-stated).>`

## 3. Recommendation: `<Runtime>` <+ deployment model if AgentCore> <+ compute type if AgentCore>

<rationale + the top scoring signals; business framing then technical specifics. Quote each score the
way scoring-result.json states it — a bare number. The engine publishes no maximum, so a fraction or
a percentage ("40/56", "71%") asserts something it never computed.

For an AgentCore verdict, name the compute type from design.json.agentcore_compute_type and what
drove it: microvms — "serverless microVMs (8h sessions, consumption billing, $0 during I/O wait)";
instances — "Instances compute type: AWS-managed EC2 via a capacity provider (sessions to 14 days,
GPU/instance-type choice, EC2 + management-fee billing)" and name which answer routed there
(>8h duration, GPU/heavy compute, or the instance-type requirement). Carry the scoring warning
about the 14-day ceiling and pricing model verbatim into this section.>

## 3b. System topology (multi-unit systems only — omit entirely for one unit)

`<table: unit id | workload class | verdict | trigger | one-line rationale>`
<the platform decision: consolidated onto X / split, and why; the interconnect
(queue/gateway/none) in one sentence.>

## 3c. Temporal migration (temporal systems only — omit entirely otherwise)

<Worker deployment plan per task queue: Tier 1 choice + which rule fired + rationale (cite decision-refs/temporal.md). Execution-tier plan per Activity class: Tier 2 targets (Light-IO in-process with hygiene reminders, agent-session scored, short-tool/heavy mapped). Commercials: selected by CURRENT server state — self-hosted → Way 1 gets Marketplace subscribe flow; already-on-Cloud gets billing-unchanged note (never re-pitch); Way 2 gets self-host stack. Cutover runbook: the selected runbook WITH its preconditions (runbook 1's graceful-drain/Activity-retry preconditions are not optional). Bedrock follow-up: if non-Bedrock LLM calls detected AND user said Yes → point to /aws-startup-advisor:llm-to-bedrock + replay safety per decision-refs/temporal.md runbook 3 + shim caution if deeply-coupled; if user said No → "Later, optional: Bedrock" section with the same replay-safety pointer.>

## 4. Architecture diagram

<INSERT the Mermaid block + ASCII fallback produced by the Generate diagram step (Plan 3) — the
blocks themselves, pasted in. Not "see diagram.md": this doc is read on its own.>

## 5. Alternatives considered

<eliminated/lower-scored runtimes and why.>

### When to revisit AgentCore (only when design.json lists triggers)

<Include this subsection only for a unit whose design.json `agentcore_revisit_triggers` is
non-empty; omit it entirely otherwise, and never when the unit runs on AgentCore. One sentence
saying the recommendation fits what is known about the workload today, then one bullet per
trigger, quoting its `trigger` text; for a trigger whose `current` is `unknown`, say the question
was not answered. Do not add triggers the list lacks or claim AgentCore would win: each trigger
moves AgentCore closer to the recommended runtime and calls for re-running the advisor, nothing
more.>

## 6. Comparison

`<relevant rows from the runtime service cards.>`

## 7. Six dimensions

<Identity, Observability, Guardrails, Scaling, Tool/Gateway, Protocols — from the service card.>

## 8. AgentCore services to enable

<final service list from confirm.json, with why each; note which are free. When the list
includes `memory` or `gateway`: both encrypt at rest with an AWS-owned key by default; when
`compliance` names any framework other than `none`, add one line per service: Memory takes a
customer-managed KMS key only at creation (`UpdateMemory` has no key field; Security Hub
control BedrockAgentCore.3 checks it), and Gateway takes one at creation or later through
`UpdateGateway` (Security Hub control BedrockAgentCore.4 checks it); when compliance is
`none`, say the AWS-owned key is the recommendation and no customer-managed key is
configured.>

## 9. Bedrock model

<per model-bearing unit: model display name, path-specific model ID, API path, resolved
invocation/CRIS ID or TODO, joint-decision reasoning, compatibility groups, architecture impacts,
[BLOCKS]/[TUNE], evaluation mode, rollout gate, catalog date, and live verification status.
State that runnable account access is established only when the live probe passed. For migrate,
include "see the llm-to-bedrock skill for pricing".>

## 9b. Bedrock security posture (model-bearing units only — omit entirely when no unit calls a model)

<The Bedrock security controls recommended for every model-bearing unit, per
`references/vendored/ai/ai-security-core.md`, keyed to the run's `compliance` answer (read from
`answers.json`; no new `design.json` field). Baseline
(recommended on every model-bearing recommendation): a Bedrock Guardrail with a prompt-attack filter,
model-invocation logging to a KMS-encrypted sink, and a per-principal token budget + throttle on the
Bedrock spend (free). When `compliance` names a framework (anything other than `none`): add the
managed-PII/PHI filter, `bedrock-runtime` VPC interface endpoints, a customer-managed KMS key on the
guardrail and AgentCore memory, invocation-logging retention, and — when EU users or GDPR are in scope —
the EU AI Act obligations and the NIST AI RMF / ISO 42001 crosswalk (Parts 7–8). State that the
generated POC's IAM is intentionally unconditioned (the `iam_policy.py` CLI emits no
`bedrock:GuardrailIdentifier` pin) and that private-beta/production readiness requires creating the
Guardrail and enforcing it per Part 4 — **IAM-pinned on the native `converse`/`invoke` paths** (the
Allow `ArnLike` + its paired `ArnNotLike` Deny + an `ApplyGuardrail` grant) and **applied with the
`ApplyGuardrail` API in application code on the `messages` / OpenAI-compatible / `mantle_*` paths**,
where the `GuardrailIdentifier` key is not honoured — so a call that omits the guardrail fails closed.
The Maturity and launch readiness section lists a model-bearing Guardrail as a required control
(`references/decision-refs/maturity-readiness.md`). One paragraph; do not restate the full control table.>

## 10. Cost magnitude

<When estimate.json.model_spend_dominates is true, the first sentence of this section is "Model spend dominates: about N% of the estimated monthly cost" (N = 100 × model_share_of_total) and name the token levers from cost-levers.md (model tier routing, prompt caching, batch inference) before the table.>

<Only when estimate.json.model_spend_dominates is true or the user asked to cap or govern AI spend: one awareness sentence that Amazon Bedrock Gateway (per-user and per-group dollar spend limits on model requests) and smart routing in Amazon Bedrock are in gated preview for select customers, linking https://aws.amazon.com/about-aws/whats-new/2026/12/amazon-bedrock-gateway-smart-routing-gated-preview/. Never recommend either as the pick, never put a saving or price for them in the band or the table, and do not replace the model tier routing lever with them.>

<Build paths (estimate.json exists): the band + assumptions + "order-of-magnitude" disclaimer; note that per-unit breakdown and cost drivers are detailed in estimate.json.
Migrate (estimate.json exists): present the per-unit target-state bands + breakdown from estimate.json. ALSO note that precise TCO comparison and current-spend delta are produced by the migration plugins. Do NOT invent a dollar band for anything estimate.json lacks (e.g., if Estimate failed, or for add_capabilities which bypasses Estimate).>

<Build paths, last line of the section: one sentence that the POC and the first months of
run-rate are what AWS Activate credits exist for — if the founder has not applied, the
`prefill-aws-activate-credits-application` skill stages the application from their answers;
if they have credits, the Cost magnitude band is what the credits draw down. Never a dollar
figure for the credits and never a row in the estimate.>

## 11. Next steps

<scaffolding pointers; handoff pointers if applicable. For AgentCore Build paths, point to the
deployment plan at `plan.md` (the staged idea → **plan** → deploy steps) and the generated POC at
`poc/` — agent code + deploy.sh + README — and note the user runs `./deploy.sh` themselves (it
creates real, billable AWS resources).>

## 12. Freshness footer

<from freshness.md template: date; AWS MCP Server-verified fields; public-web-verified Temporal / AWS Marketplace facts with source URLs and verification dates when Temporal units exist; cached fields with original snapshot dates; verify disclaimer.>

## Maturity and launch readiness

<target maturity; readiness status; control gaps; tier-appropriate release and evaluation gates; recommendation status; deferred verification requirements with owners. State that a provisional recommendation or deployable POC is not private-beta/production launch approval. Include an I/O-wait billing benefit only when current-run verification records support it.>
