# AI-Only Migration — Clarify Requirements

**Standalone flow** — Used when ONLY `ai-workload-profile.json` exists (no infrastructure or billing artifacts). Infrastructure stays where it runs today; only AI/LLM calls move to AWS Bedrock.

**Input contract.** The only profile this flow reads is the provider-neutral `ai-workload-profile.json` (`schema_version`, `ai_sources[]`, `gateways[]`), already accepted by `scripts/validate-ai-profile.py`. Use that script's JSON summary for every detected value below. A 1.1 or 1.2 profile also carries `integration`; from it the summary reports `ai_framework_detected` and `ai_vision_detected`. Both are `null` for a 1.0 profile or when the evidence is not definitive, and then Q1 and Q6 are asked, not extracted. `ai_vision_detected` is only `"vision"` or `"audio"`: finding no image or audio input does not prove the app sends only text, so Q6 is then asked. The one change this flow makes to the profile is a model the user corrects (§ Model corrections). Do not scan application code or IaC, and do not read usage-profile files or any other run file except `migration-preview.json`, for the fast-path check in Step 1.5 and the measured values Q3 and Q7 show: only the validator summary and that file's `measured_usage.answers` can supply an extracted answer. Q7 also reads this skill's `references/vendored/ai/token-volume-tiers.json` for its band bounds.

Produces the same `preferences.json` output but with `design_constraints` limited to region and compliance, `startup_constraints` populated, and `ai_constraints` fully populated. Questions are presented in **two progressive batches** with an intermediate save — partial answers persist across sessions.

---

## Combined mode

These rules apply only when `$MIGRATION_DIR/host-answers.json` exists (`SKILL.md` § Combined mode), on the Step 1.5 fast path as well as in Step 2. Everything else in this file is unchanged.

- **Host answers.** For each wrapper in the file's `design_constraints`, copy it into `preferences.json` `design_constraints` as written. The host writes each one with `source: "host:<host_skill>"` and no `question_id`, because its question numbers are not this file's. A `compliance` wrapper replaces Q1.5: do not ask it, do not add the Q1.5 caveat, and record `"Q1.5"` in `metadata.questions_from_host` (create the array), not in the other three lists. A `target_region` wrapper replaces the derivation in Step 3. "Use defaults for the rest" never changes a host answer.
- **Q4.** When `infrastructure_moves` is `true`, the infrastructure moves to AWS with the AI calls, so Q4 does not apply: do not ask it and do not write `cross_cloud`.
- **Step 1.** When `infrastructure_moves` is `true`, replace the two lines under the heading with: "[host_skill] is moving your infrastructure. These questions cover the AI calls."
- **Q11.** When the file has `startup_constraints` with a `startup_program_status` wrapper, the host already asked about credits: copy the wrapper into `preferences.json` `startup_constraints` as written, do not ask it, and record `"Q11"` in `metadata.questions_from_host`, not in the other three lists. Otherwise Q11 is still asked.
- **Step 4.** When `stop_after` is `clarify`, follow `SKILL.md` § Combined mode after the status update instead of continuing to Design.

---

## Step 0: Prior Run Check

Check `$MIGRATION_DIR/` for existing state:

**Case 1 — Completed preferences exist** (`preferences.json` present):

> "I found existing migration preferences from a previous run. Would you like to:"
>
> 1. Re-use these preferences and skip questions
> 2. Start fresh and re-answer all questions

- If 1: delete `preferences-draft.json` if it exists, then skip to Step 4, which checks the existing `preferences.json` before Clarify completes.
- If 2: delete `preferences.json` and `preferences-draft.json` (if present), continue to Step 1.

**Case 2 — Draft preferences exist** (`preferences-draft.json` present, no `preferences.json`):

> "I found a partial set of answers from a previous session (1 of 2 batches completed). Would you like to:"
>
> 1. Resume from where you left off — I'll pick up the remaining questions
> 2. Start fresh and re-answer all questions

- If 1: load the draft, skip Batch 1 in Step 2, present Batch 2 directly. Do not show the Step 1.75 sheet again: take the Q7 value and the confirmed and declined signals from the draft's `metadata.sheet_decisions`. A draft without `sheet_decisions` was saved before the sheet's decisions were kept: run Step 1.75 again before Batch 2.
- If 2: delete `preferences-draft.json`, continue to Step 1.

**Case 3 — No prior state**: Continue to Step 1.

---

## Step 1: Present AI Detection Summary

> **AI-Only Migration Detected**
> This release migrates AI calls only. Infrastructure stays where it runs.
>
> **AI sources:** [one line per `ai_sources[]` entry: `provider` via `source_service`, plus "through [gateway product]" for each name in `via_gateways` when every model of the source lists it and the source's `direct` is not `true`, else "partly through [gateway product]"]
> **Models detected:** [each source's `models[].model`, with `raw_model` when it differs and "through [gateway product]" for each name in that model's `via_gateways`, written "directly and through [gateway product]" when the model's `direct` is `true`; "not observed" when `model_evidence` is `not_observed`]
> **Gateway/router:** [each `gateways[].product` with "upstreams unresolved" when `upstream_evidence` is `unresolved`, or "None (direct SDK)"]

---

## Step 1.5: Fast-Path Check

Read `$MIGRATION_DIR/migration-preview.json`. Use the first line that matches:

1. The file is missing, `eligible_for_clarify_fast_path` is not `true`, or the validator summary does not report `models_extractable: true`: continue to Step 1.75, then Step 2.
2. Otherwise (the preview found nothing in `fast_path_blocked_by`): say "Your AI migration looks straightforward: one model to move to Bedrock. I need only a few answers." Run Step 1.75, then ask one batch instead of Step 2's two:
   - Always: Q1.5, Q2, Q4, and Q11. Q1.5 and Q11 are never dropped, except when a host answered them (§ Combined mode).
   - Q3 and Q7, each unless measured usage answers it (its _Skip when_ rule).
   - Q1 when `ai_framework_detected` is `null`, and Q6 when `ai_vision_detected` is `null`.
   - Q5 is extracted, because line 1 already required `models_extractable: true`.
   - Q10 when the Q2 answer is 4 (Specialized capability): ask it right after Q2 and record the answer with `chosen_by: "user"`, unless the user said "use defaults for the rest".
   - Q8 and Q9, and Q10 when the previous bullet did not ask it, take their documented defaults, recorded in `questions_defaulted` with `chosen_by: "default"`.
   - Q10.5 is not asked on this path. Each signal the user confirmed on the Step 1.75 sheet is written to `ai_constraints.mantle_requirements` as Q10.5 describes; with no confirmed signal Q10.5 takes its default.

   "Use defaults for the rest" works here as in Step 2. Then go to Step 3.

---

## Step 1.75: Mini Assumption Sheet (before Batch 1)

Before asking anything, present what the profile and the measured usage already answered as a compact confirm-or-edit sheet (sheet first, questions after the user responds). If the sheet has no rows, skip this step:

```
### AI migration assumptions — confirm or correct

**Detected from your AI profile:**
| Setting | Value | Source |
| ------- | ----- | ------ |
| Models | [every observed model, e.g. gpt-4o, claude-3-haiku] | ai-workload-profile.json |
| Framework | [ai_framework_detected, e.g. framework (LangChain)] | ai-workload-profile.json `integration` |
| Input types | [ai_vision_detected, e.g. vision] | ai-workload-profile.json `integration.capabilities_summary` |
| Provider-run features | [each mantle_signals_detected entry as model, selector, detail] | ai-workload-profile.json `mantle_signals` |
| Monthly AI spend | [the Q3 option for measured_usage.answers.ai_monthly_spend, and the measured total] | measured usage |
| Monthly AI volume | [the Q7 option for measured_usage.answers.ai_token_volume, and the measured total] | measured usage |

Reply "looks good" to continue to the remaining questions, correct any line
("model: gemini-3.8-flash"), or describe the issue in plain words.
```

Questions resolved on this sheet are **not** re-asked in the batches below; record them with `chosen_by: "extracted"` and skip their entries in Batch 1/2. Rows the user corrects become `chosen_by: "user"`. The sheet never assumes a value: every question without a detected row stays in the batches, and only "use defaults for the rest" applies defaults.

### Model corrections

Confirming the detected models changes nothing. When the user says a detected model is really a different model, on this sheet ("model: gemini-3.8-flash") or in Q5 ("we use X, not Y"), the profile has to change: Design, Estimate, and Generate read their models from `ai-workload-profile.json`, never from the Q5 answer. When more than one source observes the model the user names and the reply does not say which, ask. For each replaced model, use the first line that matches:

1. **Combined run** (`host-answers.json` exists, or `.phase-status.json` has `initiated_by`): do not run the script. The host skill fingerprints the profile it supplied. Tell the user that this run stays designed for the detected model, and that a model can be corrected only in a run this skill starts on its own. Record nothing: no report in a combined run would show a caveat.
2. **Otherwise**, normalize the user's model as `discover-app-code.md` Step 4 does and run:

   ```bash
   python3 <SKILL_BASE>/scripts/correct-model.py $MIGRATION_DIR --provider <provider> --source-service <source_service> --from <detected model> --to <the user's model>
   ```

   - `"ok": true`: the script replaced the model in the source, its workloads, gateway upstreams, Mantle signals, and agents, and added `user_confirmed` evidence. Run `scripts/validate-ai-profile.py` on the profile again and use that summary from here on, then run Discover Step 2d again so `migration-preview.json` names the corrected model. Tell the user which model was replaced, and that usage measured under the old name is no longer matched to it.
   - A non-zero exit changed nothing. Quote `detail` and ask again. `model_already_observed` means the user's model is already in that source: two observed models cannot be merged here.

Adding a model the scan did not find, or removing one, is not a correction: tell the user to supply a corrected profile to Discover. Record Q5 with `chosen_by: "user"` and the profile's models after every correction.

Show the **Models** row under "Detected" only when the validator summary reports `models_extractable: true`, and list every observed model. If it is `false`, leave the row out of the sheet and ask Q5 in Batch 1 with the detected models as the suggested answer; a user who confirms them records `chosen_by: "user"`. Show **Framework** only when `ai_framework_detected` is not `null`, and **Input types** only when `ai_vision_detected` is not `null`. Show **Provider-run features** only when `mantle_signals_detected` is not empty (Q10.5), and **Monthly AI spend** and **Monthly AI volume** only when Q3's and Q7's _Skip when_ rules apply. The **Provider-run features** row confirms the detected signals for Q10.5, which is still asked for what no signal answered and is never recorded as `extracted`. A corrected spend or volume row records the Q3 or Q7 option the user names with `chosen_by: "user"`.

**Sheet decisions on Batch 2 questions.** The Monthly AI volume row answers Q7 and the Provider-run features row answers part of Q10.5, and both are Batch 2 questions. Keep what the user decided on the sheet: the Q7 value (the measured tier with `chosen_by: "extracted"`, or the option the user corrected it to with `chosen_by: "user"`), and each detected signal as confirmed or declined. The Batch 1 draft saves them in `metadata.sheet_decisions`. They hold on every path: a later batch, a resume, the fast path, and "use defaults for the rest" never replace a corrected volume, bring back a declined signal, or drop a confirmed one.

---

## Step 2: Ask Questions in Progressive Batches (Q1–Q11, incl. Q1.5)

Questions are presented in two batches with a save after the first. The user can skip individual questions (defaults applied), say **"use defaults for the rest"** to apply defaults for all remaining questions and proceed immediately, or answer normally.

### Batch 1 — AI Strategy & Setup (Q1–Q5 + Q1.5)

Present with this intro:

```
Before designing your Bedrock migration, I have two short sections of questions.
You can answer each, skip individual ones (I'll use sensible defaults),
or say "use defaults for the rest" at any point.

Let's start with your AI strategy and current setup.

--- AI Strategy & Setup ---
```

## Q1 — AI framework or orchestration layer (select all that apply)

_Skip when:_ the validator summary reports a non-null `ai_framework_detected`. Record that list with `chosen_by: "extracted"` and `source: "ai-profile:integration"`, and do not present this question. Otherwise, when the summary lists a gateway, present the confirm card below with option 2 as the detected value and the gateway product as the evidence. Otherwise present the full question.

**Gateway confirm card:**

> Your AI profile shows calls through **[gateway product, e.g. openrouter]**.
>
> 1. **That's right** — the gateway is how our app reaches the models
> 2. **Edit** — show me all framework options
> 3. **Gateway plus a framework** — show me all framework options with the gateway selected

Accept → record `["llm_router"]` with `chosen_by: "user"`. Edit or option 3 → fall through to the full question below, with option 2 preselected for option 3.

> 1\) No framework — direct API calls | 2\) LLM router/gateway | 3\) LangChain / LangGraph | 4\) Multi-agent framework | 5\) OpenAI Agents SDK | 6\) MCP/A2A | 7\) Voice platform

| Answer                             | Recommendation Impact                                                                                     | Migration Effort  | Timeline                                             |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------- | ----------------- | ---------------------------------------------------- |
| 1) No framework — direct API calls | Swap SDK calls to Bedrock SDK; evaluate AgentCore (Harness) if planning agentic                           | Low               | 1–3 weeks depending on call sites                    |
| 2) LLM router/gateway              | Add Bedrock as provider in gateway config; no app code changes; verify SigV4 auth                         | Minimal           | Hours to 1–3 days                                    |
| 3) LangChain / LangGraph           | Provider swap via `ChatBedrock`; chains/graphs/tools preserved; validate tool schemas                     | Low               | 1–3 days; 1 week if complex graphs                   |
| 4) Multi-agent framework           | Path 1: Keep framework, swap LLM provider (lower effort). Path 2: Migrate to Bedrock multi-agent (deeper) | Medium            | Path 1: 3–5 days; Path 2: 2–4 weeks                  |
| 5) OpenAI Agents SDK               | Highest effort; tightly coupled to OpenAI API; recommend AgentCore (Harness, or Runtime for code loops)   | High              | 2–4 weeks                                            |
| 6) MCP / A2A                       | AgentCore supports MCP natively (Gateway exposes tools as MCP); A2A interop; recommend AgentCore          | Low–Medium        | 3–5 days MCP; 1–2 weeks A2A                          |
| 7) Voice platform                  | If platform supports Bedrock natively → config change; otherwise evaluate Nova 2 Sonic                    | Minimal to Medium | Hours if native; 2–3 weeks if Nova 2 Sonic migration |

> **Never recommend classic Bedrock Agents (`bedrock-agent`) as a migration target.** It is in maintenance mode and closed to new customers as of July 30, 2026 ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/06/aws-service-availability/)). Agentic targets are AgentCore Harness (config-based, default) or AgentCore Runtime (code-defined loops).

### Combination Logic

| Combination                          | Approach                                                                                               |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------ |
| 1 only                               | Simplest path — direct SDK migration                                                                   |
| 2 only                               | Quick win — gateway config change, skip SDK migration steps                                            |
| 2 + any other                        | Gateway swap is the quick win; assess framework migration as separate workstream                       |
| 3 + 1                                | Two workstreams: LangChain provider swap (fast) + direct call migration (slower)                       |
| 4 + 6                                | Complex — multi-agent with MCP tooling; recommend AgentCore to unify orchestration and tools           |
| 5 + anything                         | 5 is the long pole; plan timeline around Agents SDK migration; other layers may be quick wins          |
| Multiple frameworks (3+4, 3+5, etc.) | Assess independently; prioritize by traffic volume or business criticality; consolidate post-migration |

If answer includes 2 and no other selections, skip or abbreviate SDK migration steps. If answer is 1 only, proceed with standard model migration flow.

Interpret → `ai_framework` array. Default: auto-detect, fallback `["direct"]`.

## Q1.5 — Do you have any compliance or regulatory requirements? (select all that apply)

Compliance gates Bedrock regions, models, and logging **even though your infrastructure stays where it is** — customer data flows to AWS the moment model calls do. The impacts below are the Bedrock-specific subset that applies on this path.

> Even with infrastructure staying where it is, your prompts and completions will be processed on AWS. Compliance requirements determine which Bedrock regions, models, and configurations are available.
>
> 1\) None | 2\) SOC 2 / ISO 27001 | 3\) PCI DSS | 4\) HIPAA | 5\) FedRAMP / Government | 6\) GDPR / Data residency | 7\) CCPA / CPRA | 8\) I don't know
>
> _(Multiple selections allowed)_

| Answer            | Bedrock Impact                                                                                                                                                                                                                  |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| None              | Full model catalog, any Bedrock region; `global.` inference profiles allowed                                                                                                                                                    |
| SOC 2 / ISO 27001 | CloudTrail on Bedrock API calls; encryption at rest for Knowledge Bases and logs                                                                                                                                                |
| PCI DSS           | No cardholder data in prompts without tokenization; CloudTrail + scoped IAM; dedicated logging config                                                                                                                           |
| HIPAA             | BAA required before PHI in prompts; BAA-eligible Bedrock models only; **Guardrails PII masking does NOT apply to CloudWatch logs — original content is logged; encrypt with KMS + restrict IAM**; us-east-1/us-west-2 preferred |
| FedRAMP           | GovCloud Bedrock only (us-gov-east-1/us-gov-west-1) — materially smaller model catalog; verify target model availability before committing the migration                                                                        |
| GDPR              | EU Bedrock regions (eu-west-1, eu-central-1); **geographic (`eu.`) inference profiles only — `global.` profiles route outside the EU boundary**; document cross-border transfer from your current EU provider                                     |
| CCPA / CPRA       | Prompt/completion retention policy; deletion workflow for logged content; CloudTrail audit logging                                                                                                                              |

Interpret → `design_constraints.compliance` array (same format as the full flow). An explicit user answer of 1 records `["none"]` with `chosen_by: "user"`. **Skip/default records `["unknown"]`** (never a silent "none" — full-flow Q2 semantics: behaves like "none" for service selection) with `chosen_by: "default"`, `source: "default:Q1.5"` — and append the caveat "Compliance requirements were not confirmed by the user" to `metadata.report_caveats[]` (create the array if absent) so downstream reports surface it. Cross-check with Q4: a GDPR answer constrains the target region jointly with cross-cloud latency.

## Q2 — What matters most for your AI application?

> 1\) Best quality/reasoning | 2\) Fastest speed | 3\) Lowest cost | 4\) Specialized capability (→ Q10\) | 5\) Balanced | 6\) I don't know

These impacts apply to a source with no same model on Bedrock; a source with one keeps it (Q5 override hierarchy).

| Answer   | Model Impact                                        |
| -------- | --------------------------------------------------- |
| Quality  | Claude Sonnet 5 primary; Opus 5.5 for hardest tasks |
| Speed    | Claude Haiku 5.5; also Nova Micro/Lite              |
| Cost     | Claude Haiku 5.5 or Nova Micro                      |
| Special  | Deferred to Q10                                     |
| Balanced | Claude Sonnet 5                                     |

Interpret → `ai_priority`: 1 → `"quality"`, 2 → `"speed"`, 3 → `"cost"`, 4 → `"balanced"` (Q10 decides), 5 → `"balanced"`, 6 → `"balanced"`. Default: 5 → `"balanced"`.

## Q3 — Monthly AI spend with your current AI providers?

_Skip when:_ `migration-preview.json` has `measured_usage.answers.ai_monthly_spend` and it is not `null`. Record that value with `chosen_by: "extracted"` and `source: "migration-preview.json:measured_usage.monthly_cost_usd"`, show it on the Step 1.75 sheet, and do not present this question. `scripts/migration-preview.py` sets it only when the usage readers measured a full month of every AI source the profile lists and every cost is known; never work the value out yourself. Otherwise ask as below, and when `spend_not_answered_because` is not empty, say why the measured figure is incomplete in one sentence.

**Measured spend.** When `migration-preview.json` has `measured_usage` and its `monthly_cost_usd` is not `null`, say before the options: "Measured: $[monthly_cost_usd] in total ([each source in `sources`: its provider, its monthly_cost_usd, over its active_days days])." Give each source its own period, never one period for the total. After a source whose `partial_window` is true, add "(only [active_days] days of activity, not scaled to a month)"; after a source whose `uncosted_service_tiers` is not empty, add "(excludes [uncosted_service_tiers] tier spend)". When `overlap_excluded` is not empty, add "(OpenRouter rows for [models] are left out so their BYOK traffic, which a direct provider's usage also counts, is not counted twice)", followed by each entry's `note` when it has one (a `mixed` row's note says its OpenRouter-funded usage is not in this total), and say the total leaves out $[spend_excludes_usd] when that is above zero. When an OpenRouter source has `byok_inference_included_usd` above zero, say that part of the total is billed by the user's own provider keys. Then mark the option that total falls in as "(measured)". When `monthly_cost_usd` is `null`, say which source's spend is not available and mark nothing. Either way the user answers, and the answer is recorded with `chosen_by: "user"`.

> 1\) < $500 | 2\) $500–$2K | 3\) $2K–$10K | 4\) > $10K | 5\) Don't know

Interpret → `ai_monthly_spend`: 1 → `"<$500"`, 2 → `"$500-$2K"`, 3 → `"$2K-$10K"`, 4 → `">$10K"`. Default: 2 → `"$500-$2K"`.

## Q4 — Cross-cloud API call concerns

Unique to AI-only: infrastructure stays with its current provider while AI calls route to AWS.

> 1\) Latency critical — AI in hot path | 2\) Latency acceptable — async/users can wait | 3\) Concerned about egress costs | 4\) Want to test first — parallel running

| Answer           | Impact                                         |
| ---------------- | ---------------------------------------------- |
| Latency critical | VPC endpoint; closest region to current deployment |
| Acceptable       | Standard endpoint; region by cost              |
| Egress concerned | PrivateLink; egress cost analysis              |
| Test first       | Phased migration; parallel running guidance    |

Interpret → `cross_cloud`. Default: 2 → `"latency-acceptable"`.

## Q5 — Current model in use?

Establishes baseline Bedrock recommendation. Override hierarchy: Q10 special features > the same model on Bedrock > Q2 priority > Q7/Q8 volume/latency > Q5 baseline.

_Skip when:_ the validator summary reports `models_extractable: true` — every source has `model_evidence: "observed"` and every observed model has at least one `confidence: "high"` evidence entry (user-confirmed evidence is always `high`) — auto-detect with `chosen_by: "extracted"`, `source: "ai-profile:ai_sources[].models"`, and do not present this question. The detected models are already shown in the Step 1 summary. Otherwise, present the question with the detected model(s) offered as the suggested answer. With 2+ detected models, record `ai_model_baseline` as an array (one entry per model).

> 1\) Gemini Flash | 2\) Gemini Pro | 3\) GPT-3.5 Turbo | 4\) GPT-4/4 Turbo | 5\) GPT-4o | 6\) GPT-5.4/Mini/Nano | 7\) GPT-5.6 Sol/Terra/Luna | 8\) GPT-5/5.x (older) | 9\) GPT-5.5/Pro | 10\) GPT-6/6.1 (Astra/Sol/Luna) | 11\) o-series | 12\) Claude (Anthropic SDK) | 13\) Other/Multiple | 14\) Don't know

| Source        | Baseline Recommendation        | Pricing Context                    |
| ------------- | ------------------------------ | ---------------------------------- |
| Gemini Flash | Claude Haiku 5.5 (US Geo: $0.11/$0.55 up to 100K prompt tokens; $0.55/$2.75 above 100K) | Compare the exact Flash model and target token counts; savings are tier-dependent |
| Gemini Pro    | Claude Sonnet 5 ($2/$10)       | Comparable tier                    |
| GPT-6/6.1 (Astra/Sol/Luna) | **Same model on Bedrock** | ~10% over OpenAI std (DR tier); Astra/6.1 Sol also support Ultrafast |
| GPT-6.1 Terra              | **Same model on Bedrock** | Use the model-specific endpoint and context-tier prices in the [GPT-6.1 Terra model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.html); compare against measured source spend or verified source rates. |
| GPT-5.6 (any) | **Same model on Bedrock**      | ~10% over OpenAI std (DR tier)     |
| GPT-5.5       | **Same model on Bedrock**      | In-Region (mantle) ~10% over OpenAI std; no Geo or Global price published |
| GPT-5.4       | **Same model on Bedrock**      | In-Region (mantle) ~10% over OpenAI std; no Geo or Global price published |
| GPT-3.5 Turbo | GPT-5.6 Luna; or Claude Haiku 5.5 | At equal billed volumes and 2:1 input/output, Haiku US Geo is 56.25% cheaper up to 100K prompt tokens; Luna is 54.29% cheaper above 100K while Luna remains within 272K. Recount target tokens; if request size is unknown, present both Haiku tiers. |
| GPT-4/4 Turbo | GPT-5.6 Terra; or Sonnet 5     | Not on Bedrock — offer both        |
| GPT-4o        | GPT-5.6 Terra; or Sonnet 5     | Not on Bedrock — offer both        |
| GPT-5.4 Mini  | GPT-5.6 Luna; or Nova Lite     | Mini not on Bedrock — offer both   |
| GPT-5.4 Nano  | GPT-5.6 Luna; or Nova Micro    | Nano not on Bedrock — offer both   |
| GPT-5.x Pro   | GPT-5.6 Sol; or Claude Opus 5.5 | Pro not on Bedrock — offer both    |
| GPT-5/5.1/5.2 | GPT-5.6 Terra; or Sonnet 5     | Not on Bedrock — offer both        |
| o-series      | GPT-5.6 Sol/Terra; or Sonnet 5 | Not on Bedrock — offer both        |
| Claude (any)  | Same model on Bedrock          | Client swap only — no model change |

**Same-model rows first.** GPT-6 Astra / GPT-5.6 / 5.5 / 5.4 sources map to themselves.
Design applies the model-specific API and region gate; Clarify records the baseline only.
Astra Standard mantle supports `us-east-1` and `us-west-2`; runtime uses US Geo / Global CRIS. GPT-5.6, GPT-5.5
and GPT-5.4 also have runtime CRIS (`us.` / `global.`). GPT-5.x in-region costs about 10% above OpenAI standard,
while GPT-5.6 Global CRIS uses the standard rate. For Astra, compare its separately dated
inference/context tier against the source price before claiming savings or parity.
For sources without a Bedrock equivalent, present a same-vendor upgrade and a cross-family option.

Override examples: GPT-4 + Q2=cost → Haiku; Flash + Q10=extended thinking → Sonnet; GPT-4o + Q10=speech → Nova 2 Sonic; GPT-5.5 + Q2=cost → GPT-5.5, with Sonnet 5 named as the cost alternative.

Interpret → `ai_model_baseline`. Default: auto-detect, fallback Q2 priority-based. An answer that replaces a detected model follows § Model corrections first; `ai_model_baseline` then lists the profile's models, and no later phase reads it for a model name.

### Batch 1 → Save Draft and Present Batch 2

After the user responds to Batch 1:

1. Interpret all Batch 1 answers (apply interpret rules above; apply defaults for skipped questions).
2. Write `$MIGRATION_DIR/preferences-draft.json` with Batch 1 answers and the Step 1.75 sheet's decisions on Batch 2 questions (`sheet_decisions`; leave out a key whose row the sheet did not show):

```json
{
  "metadata": {
    "draft": true,
    "batches_completed": ["ai-strategy"],
    "batches_remaining": ["ai-technical"],
    "migration_type": "ai-only",
    "timestamp": "<ISO timestamp>",
    "discovery_artifacts": ["ai-workload-profile.json"],
    "questions_asked": ["Q1", "Q2", ...],
    "questions_defaulted": [...],
    "sheet_decisions": { "ai_token_volume": { "value": "medium", "chosen_by": "extracted" }, "mantle_signals": { "confirmed": [...], "declined": [...] } }
  },
  "design_constraints": { ... },
  "ai_constraints": { ... }
}
```

1. Present Batch 2:

```
Got it — your AI strategy preferences are saved.

Last section — 7 questions about your technical requirements, then your answers are saved.
You can answer each, skip individual ones, or say "use defaults for the rest."

--- Technical Requirements ---
```

**"Use defaults for the rest" handling:** If the user says this during Batch 1, apply defaults for all unanswered Batch 1 questions and all Batch 2 questions, then skip directly to Step 3. **Skip the Batch 1 draft save on this path** — assembly happens in the same turn, so a draft would serve no crash-recovery purpose.

### Batch 2 — Technical Requirements (Q6–Q11)

## Q6 — What input types must the model accept: text only, images (vision), or audio/video?

_Skip when:_ the validator summary reports a non-null `ai_vision_detected`. Record it with `chosen_by: "extracted"` and `source: "ai-profile:integration.capabilities_summary"`, and do not present this question. Otherwise ask.

> 1\) Text only | 2\) Vision required | 3\) Audio/Video inputs

| Answer      | Impact                                                                                                          |
| ----------- | --------------------------------------------------------------------------------------------------------------- |
| Text only   | Full model catalog                                                                                              |
| Vision      | Claude Sonnet or Haiku (both support multimodal vision); Nova Micro excluded (text-only)                        |
| Audio/Video | Nova 2 Sonic (audio). Nova Reel v1 is past EOL (2026-09-30) with no Active replacement in the registry — do not recommend it. Claude excluded for audio/video input |

Interpret → `ai_vision`: 1 → `"text-only"`, 2 → `"vision"`, 3 → `"audio"`. Default: 1 → `"text-only"` (no constraint).

## Q7 — Monthly AI usage volume

_Skip when:_ `migration-preview.json` has `measured_usage.answers.ai_token_volume` and it is not `null`. Record that tier with `chosen_by: "extracted"` and `source: "migration-preview.json:measured_usage.total_tokens"`, show it on the Step 1.75 sheet, and do not present this question. `scripts/migration-preview.py` sets it only when the usage readers measured a full month of every AI source the profile lists; never work the tier out yourself and never fill it from a usage-profile file. Otherwise ask as below unless the user says "use defaults for the rest", and when `volume_not_answered_because` is not empty, say why the measured figure is incomplete in one sentence. A volume the user corrected on the Step 1.75 sheet (also when it comes from a resumed draft's `metadata.sheet_decisions`) wins over this rule: record the option the user named with `chosen_by: "user"`, and do not replace it with the measured tier.

**Measured volume.** When `migration-preview.json` has `measured_usage`, say before the options: "Measured: [total_tokens] tokens in total ([each source in `sources`: its provider, its total_tokens, over its active_days days])." After a source whose `partial_window` is true, add "(only [active_days] days of activity, not scaled to a month)", add "(some usage could not be read: [capture_warnings])" when a warning names a file other than an hourly or minute file, and add the same `overlap_excluded` note as Q3. Then mark the option whose tier in `references/vendored/ai/token-volume-tiers.json` contains that total (`min_tokens` inclusive, `max_tokens` exclusive) as "(measured)". The user still answers, and the answer is recorded with `chosen_by: "user"`.

> 1\) < 1M tokens | 2\) 1M to under 10M | 3\) 10M to under 100M | 4\) 100M or more | 5\) Don't know

| Answer    | Impact                                             |
| --------- | -------------------------------------------------- |
| Low       | On-demand; no provisioned throughput               |
| Medium    | On-demand with prompt caching analysis             |
| High      | Provisioned throughput analysis; prompt caching    |
| Very high | Provisioned throughput required; capacity planning |

Interpret → `ai_token_volume`: 1 → `"low"`, 2 → `"medium"`, 3 → `"high"`, 4 → `"very_high"`. Default: 2 → `"medium"`.

These options, bands, and values are defined once in `references/vendored/ai/token-volume-tiers.json`; keep this question identical to it.

## Q8 — Response speed importance

Present with concrete anchors: Critical = autocomplete/live chat; Important = chat assistant; Flexible = reports/batch.

> 1\) Critical (< 500ms) | 2\) Important (< 2s) | 3\) Flexible (2–10s)

| Answer    | Impact                                                       |
| --------- | ------------------------------------------------------------ |
| Critical  | Haiku/Nova Micro candidates; stream, verify model-specific quotas/capacity, and measure latency at the chosen effort level |
| Important | Sonnet 5 with streaming; standard on-demand                  |
| Flexible  | Any model; batch inference for cost savings                  |

Interpret → `ai_latency`: 1 → `"critical"`, 2 → `"important"`, 3 → `"flexible"`. Default: 2 → `"important"`.

## Q9 — AI task complexity

Present with concrete examples: Simple = classify/extract/summarize; Moderate = analyze+JSON/few-shot; Complex = multi-turn reasoning/tool use/agentic.

> 1\) Simple | 2\) Moderate | 3\) Complex

| Answer   | Impact                                                                |
| -------- | --------------------------------------------------------------------- |
| Simple   | Haiku/Nova Micro sufficient; significant cost savings                 |
| Moderate | Sonnet 5 recommended; Haiku may suffice with prompt engineering       |
| Complex  | Sonnet 5 required; extended thinking considered (note: on Sonnet 5.5, turning off up-front thinking requires `thinking: {"type": "between_tools"}` instead of "disabled" at high effort or below); Opus 5.5 for hardest |

Interpret → `ai_complexity`: 1 → `"simple"`, 2 → `"moderate"`, 3 → `"complex"`. Default: 2 → `"moderate"`.

## Q10 — Specialized features needed

> 1\) Function calling | 2\) Ultra-long context (> 300K) | 3\) Extended thinking | 4\) Prompt caching | 5\) RAG optimization | 6\) Agentic workflows | 7\) Real-time speed | 8\) Image generation | 9\) Conversational speech | 10\) None

| Answer                               | Recommendation Impact                                                                                                                                                                                                                                                                                                                                                                                               |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Function calling / Tool use          | Claude Sonnet 5 — best-in-class tool use on Bedrock via structured JSON tool schemas; supports parallel tool calls and multi-turn tool use                                                                                                                                                                                                                                                                          |
| Ultra-long context (> 300K tokens)   | Claude Opus 5.5 (1M context, 128K output; London in-region or a verified Geo/Global CRIS profile on runtime), or Claude Sonnet/Opus 4.6 long-context SKUs where available (standard on-demand for 4.6 matches base tier in US East N. Virginia per [Amazon Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)); or Nova 2 Lite (1M) for a very large native context window at low cost. Llama 4 Scout (10M) / Maverick (1M) are Legacy (EOL 2027-03-30) and Nova 2 Pro is a gated preview — neither is a target |
| Extended thinking / Chain-of-thought | Claude Sonnet 5 with adaptive thinking; Claude Opus 5.5 for demanding reasoning (adaptive thinking always on; default medium effort; no manual budget_tokens). Use London runtime in-region or a verified runtime CRIS profile; select Opus 4.6 instead when Batch is required                                                                                                                                                                  |
| Prompt caching                       | Claude Sonnet 5 with prompt caching enabled; cost savings analysis included. **Caveat:** caching only helps for long, repeated context (system prompts, documents). Per-model minimum token thresholds (~1K–4K tokens) and TTL apply — short prompts won't cache. Verify current minimums at docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html before recommending.                                  |
| RAG optimization                     | Amazon Bedrock Knowledge Bases recommended alongside model; Titan Embeddings for vector store                                                                                                                                                                                                                                                                                                                       |
| Agentic workflows                    | Claude Sonnet 5 with AgentCore (Harness); multi-agent orchestration guidance included                                                                                                                                                                                                                                                                                                                               |
| Real-time speed (< 500ms)            | Claude Haiku 5.5 or Nova Micro candidates; tune effort, stream, and measure whether the latency target is met                                                                                                                                                                                                                                                                                                                                                |
| Multimodal with image generation     | Claude Sonnet 5 (vision) + Stability AI for generation (Core cost-first / Ultra quality-first)                                                                                                                                                                                                                                                                                                                      |
| Real-time conversational speech      | Amazon Nova 2 Sonic recommended for speech-to-speech; latency guidance included                                                                                                                                                                                                                                                                                                                                     |
| None                                 | Default recommendation from Q2 priority stands                                                                                                                                                                                                                                                                                                                                                                     |

Interpret → `ai_critical_feature`: 1 → `"function_calling"`, 2 → `"ultra_long_context"`, 3 → `"extended_thinking"`, 4 → `"prompt_caching"`, 5 → `"rag"`, 6 → `"agentic"`, 7 → `"realtime_speed"`, 8 → `"image_generation"`, 9 → `"speech"`, 10 → `"none"`. Default: 10 → `"none"` (no override).

## Q10.5 — Mantle-only requirements (asynchronous inference, provider-run tools, Projects/Workspaces, single-Region processing)

Amazon Bedrock serves most applications on `bedrock-runtime`; a few needs exist only on `bedrock-mantle`. Answer per workload, or "none" / "all".

_Never skipped:_ ask it in Batch 2 unless the user says "use defaults for the rest". A signal in the validator summary's `mantle_signals_detected` (selector, model, detail) is confirmed on the Step 1.75 sheet, shown as `[model] — [selector] — [detail]`, and not by a second question here: a signal the user left unchanged is written with `source: "detected"`, and one the user declined is dropped. A confirmed signal answers its own sub-question: `background_inference` answers a, `web_search` and `server_side_tools` answer b, and `projects` and `workspaces` answer c. Ask only the sub-questions no signal answered. Sub-question d is always asked, because code cannot show a single-Region requirement.

> a. Does any workload rely on asynchronous/background inference — long-running requests you submit now and poll for later?
>
> b. Does any workload use server-side or pre-configured tools run by the provider — including web search, hosted MCP servers, code execution or file search? (Your own client-side function tools do not count.)
>
> c. Does any workload use customer-created Projects (OpenAI) or Workspaces (Anthropic) for isolation or cost tracking?
>
> d. Does any workload have a strict requirement that inference stays in one AWS Region? If so, which Region?

| Answer                            | Recommendation Impact                                                                                                                                                                                                      |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| a = yes                           | `background_inference` → Mantle for that workload (`bedrock-runtime` rejects `background=true` with 400 — [Responses API on Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-responses-api.html), read 2026-11-07) |
| b = yes, web search               | `web_search` → Mantle (Runtime has no Web Search tool)                                                                                                                                                                     |
| b = yes, other provider-run tools | `server_side_tools` → Mantle                                                                                                                                                                                               |
| c = yes                           | `projects` (OpenAI source) / `workspaces` (Anthropic source) → Mantle (Runtime exposes only the default project)                                                                                                           |
| d = yes + Region                  | `in_region_processing` with `region` — applied by Design only when `bedrock-runtime` serves that model in that Region through a CRIS profile alone; otherwise `bedrock-runtime` in-Region                                  |
| none                              | No selector; Design records `bedrock-runtime` and states the assumption                                                                                                                                                    |

Interpret → `ai_constraints.mantle_requirements`: array of `{ workload_id, selector, source, evidence?, region? }` — `selector` ∈ `background_inference | server_side_tools | web_search | projects | workspaces | in_region_processing | none`, `source` ∈ `detected | user | none`. Default: `[{ "workload_id": "*", "selector": "none", "source": "none" }]` with `chosen_by: "default"` and the report caveat "Mantle-only requirements were not confirmed by the user; bedrock-runtime assumed". The default answers only the sub-questions no confirmed signal answered. When the user confirmed a signal on the Step 1.75 sheet, write its `source: "detected"` entry on every path, including the Step 1.5 fast path and "use defaults for the rest": write no `selector: "none"` entry, use `chosen_by: "user"`, and make the caveat "Mantle-only requirements other than the detected ones were not confirmed by the user".

`workload_id` is the `workloads[].workload_id` the answer applies to, or `*` for every workload (always `*` when the profile has no `workloads[]`; the summary's signals are per model, so use `*` unless the user names a workload). `source: "detected"` = prefilled from a summary signal and confirmed by the user (copy the signal's `detail` into `evidence`); `source: "user"` = answered without a signal (an explicit "none" answer records `{ "workload_id": "*", "selector": "none", "source": "user" }`); `source: "none"` = defaulted. `region` is required when `selector` is `in_region_processing`. The constraint wrapper uses `chosen_by: "user"` when answered or confirmed, `chosen_by: "default"` + `source: "default:Q10.5"` when skipped (append the caveat to `metadata.report_caveats[]`) — never `extracted`. `mantle_only_model_or_api` is never written here; Design derives it from the model catalog. For a workload whose source has no Mantle path (Gemini / Vertex AI, or one Design maps to a cross-family `direct` / `converse` / `gpt-oss` target), tell the user up front that a "yes" does not change the endpoint: Design keeps `bedrock-runtime` and records the requirement as a capability gap in the design (`rationale` + `capability_gaps[]`) rather than an endpoint change.

## Q11 — Have you applied for AWS Activate credits?

**Activate eligibility:** Pre-Series B, founded in the last 10 years, AWS Account on Paid Tier Plan, and either new to Activate Credits or requesting more credits than previously received. AI-only migrations are exactly the workloads Activate credits offset — Bedrock usage (Claude, Llama, Nova) is credit-eligible. **Never infer funding stage or Activate tier from Q3 spend.**

> AWS Activate credits offset Bedrock costs during and after migration — including Claude, Llama, and Nova models. Eligible startups can get $5K–$200K depending on funding stage.
>
> 1. Yes — already have AWS Activate credits
> 2. No — haven't applied yet (self-funded or pre-VC)
> 3. No — VC/accelerator-backed but haven't applied
> 4. I don't know

| Answer                     | Recommendation Impact                                                                                                 |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Already have credits       | Note credit balance in migration plan; flag Bedrock usage as credit-eligible                                          |
| No — self-funded           | Flag **AWS Activate Founders** (up to $5,000, self-service): aws.amazon.com/startups/credits — apply before migrating |
| No — VC/accelerator-backed | Flag **AWS Activate Portfolio** (up to $200,000): requires Activate Provider Org ID from your VC/accelerator          |
| Don't know                 | Surface both tiers; recommend checking with investors/accelerator for Org ID                                          |

Escalations (adapted to AI-only signals): if `ai_monthly_spend` is `">$10K"`, also flag **AWS Credits for AI Startups** ($200,000+, invite-only — contact your AWS Account Manager). If `ai_monthly_spend` is `"$2K-$10K"` or `">$10K"` AND the workload is agentic (Q1 includes 4/5/6 or Q10 = 6), also flag **AWS Generative AI Accelerator** (up to $1M credits, 8-week cohort): aws.amazon.com/startups/generative-ai/accelerator

Interpret → `startup_program_status`: 1 → `"has_credits"`, 2 → `"eligible_founders"`, 3 → `"eligible_portfolio"`, 4 → `"unknown"`. Default: 4 → `"unknown"` — downstream artifacts must use neutral Activate copy (both tiers, no "your status: eligible_*").

### Batch 2 Complete

After the user responds to Batch 2, interpret all Batch 2 answers and proceed to Step 3.

---

## Step 3: Assemble and Write preferences.json

Assemble all interpreted answers from both batches into the final file. If `preferences-draft.json` exists and was resumed in Step 0 Case 2, use it as the base — merge in Batch 2 answers, remove draft-specific metadata fields (`draft`, `batches_completed`, `batches_remaining`, `sheet_decisions`), and set `metadata.timestamp` to the current time.

Write `$MIGRATION_DIR/preferences.json`:

**Schema — AI-only structure:**

| Field                      | Path                                         | Notes                                                                                                                                                                                                                                           |
| -------------------------- | -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `migration_type`           | `metadata.migration_type`                    | `"ai-only"` — downstream skips infra phases                                                                                                                                                                                                     |
| `discovery_artifacts`      | `metadata.discovery_artifacts`               | `["ai-workload-profile.json"]`                                                                                                                                                                                                                  |
| `questions_asked`          | `metadata.questions_asked`                   | Q IDs presented AND answered by the user. A presented question resolved via "use defaults for the rest" goes in `questions_defaulted` only — the three lists stay disjoint                                              |
| `questions_defaulted`      | `metadata.questions_defaulted`               | Array of Q IDs where defaults used                                                                                                                                                                                                              |
| `questions_extracted`      | `metadata.questions_extracted`               | Array of Q IDs skipped via auto-detect                                                                                                                                                                                                          |
| `target_region`            | `design_constraints.target_region`           | Derived, precedence: Q1.5 compliance (fedramp → us-gov-west-1, gdpr → eu-west-1, hipaa → us-east-1) > Q4 cross-cloud pref > fallback us-east-1. `chosen_by: "derived"`; prompt names the rule applied |
| `compliance`               | `design_constraints.compliance`              | From Q1.5 — gates Bedrock regions/models                                                                                                                                                                                                        |
| `startup_program_status`   | `startup_constraints.startup_program_status` | From Q11                                                                                                                                                                                                                                        |
| `ai_framework`             | `ai_constraints.ai_framework`                | From Q1                                                                                                                                                                                                                                         |
| `ai_priority`              | `ai_constraints.ai_priority`                 | From Q2                                                                                                                                                                                                                                         |
| `ai_monthly_spend`         | `ai_constraints.ai_monthly_spend`            | From Q3                                                                                                                                                                                                                                         |
| `cross_cloud`              | `ai_constraints.cross_cloud`                 | From Q4 (unique to AI-only)                                                                                                                                                                                                                     |
| `ai_model_baseline`        | `ai_constraints.ai_model_baseline`           | From Q5                                                                                                                                                                                                                                         |
| `ai_vision`                | `ai_constraints.ai_vision`                   | From Q6                                                                                                                                                                                                                                         |
| `ai_token_volume`          | `ai_constraints.ai_token_volume`             | From Q7                                                                                                                                                                                                                                         |
| `ai_latency`               | `ai_constraints.ai_latency`                  | From Q8                                                                                                                                                                                                                                         |
| `ai_complexity`            | `ai_constraints.ai_complexity`               | From Q9                                                                                                                                                                                                                                         |
| `ai_critical_feature`      | `ai_constraints.ai_critical_feature`         | From Q10                                                                                                                                                                                                                                        |
| `mantle_requirements`      | `ai_constraints.mantle_requirements`         | From Q10.5 — array of `{ workload_id, selector, source, evidence?, region? }`; Design derives `mantle_selector` from it                                                                                                                          |

`ai_capabilities_required` is omitted: Q6 and Q10 already record the requirement.

Each constraint carries the FULL field shape in `references/shared/schema-preferences.md` — `value`, `chosen_by` (`user`|`extracted`|`default`|`derived`), `prompt`, `design_consequence`, and `source`/`question_id` per that file's source-field rules. (The short `{ value, chosen_by }` form shown above is an abbreviation, not the schema.) No nulls. All rules in that file apply, with two AI-only bindings: `metadata.clarify_mode` is `"fast_path"` when Step 1.5 fired, `"full"` for the two-batch flow; and this flow's `questions_extracted` is the full flow's `questions_skipped_extracted` (downstream consumers accept both names).

After writing `preferences.json`, delete `$MIGRATION_DIR/preferences-draft.json` if it exists.

---

## Step 4: Update Phase Status

Before phase completion, enforce output gate:

```bash
python3 <SKILL_BASE>/scripts/design-ai.py preferences $MIGRATION_DIR
```

It checks that `preferences.json` exists, that `metadata.migration_type` is `"ai-only"`, and that every field has the type and, for Q2 and Q6–Q10, a value this file's Interpret lines write: the same check Design and Estimate run. Do not complete Clarify until it prints `"ok": true`. On a non-zero exit, quote `detail` and use the first line that matches:

1. `error` is `preferences_invalid` and `detail` names `ai_constraints.<key>` for a key in the table below: ask that question again, write its interpreted answer into `preferences.json` with the full field shape and `chosen_by: "user"`, move its Q id into `metadata.questions_asked` and out of the other two lists, and run the check again. When the new Q2 answer is 4 (Specialized capability), ask Q10 the same way.
2. Otherwise: output "AI-only clarify output validation failed." and start fresh as in Step 0 Case 1 option 2: delete `preferences.json` and `preferences-draft.json`, then continue to Step 1.

| Key in `detail`        | Question |
| ---------------------- | -------- |
| `ai_priority`          | Q2       |
| `ai_vision`            | Q6       |
| `ai_token_volume`      | Q7       |
| `ai_latency`           | Q8       |
| `ai_complexity`        | Q9       |
| `ai_critical_feature`  | Q10      |

Use read-merge-write (as described in `SKILL.md`) to update `.phase-status.json` in the same turn as the output message:

- Set `phases.clarify` to `"completed"`
- Set `current_phase` to `"design"`

Output: "Clarification complete. Your answers are saved in `preferences.json`." Then continue to Design (SKILL.md Step 3).
