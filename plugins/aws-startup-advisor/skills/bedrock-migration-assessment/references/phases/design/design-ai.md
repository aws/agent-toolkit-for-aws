# Design

Chooses a Bedrock target, endpoint, and client API for every workload and writes `$MIGRATION_DIR/aws-design-ai.json` in the provider-neutral contract `references/vendored/ai/schema-design-aws-ai.md` (JSON Schema: `references/contracts/aws-design-ai.schema.json`). Infrastructure stays where it runs; only the AI calls move. This skill writes that contract's shape; the contract's Status section describes what gcp-to-aws and azure-to-aws emit today.

**Execute every step in order.** The inputs are `ai-workload-profile.json`, `preferences.json`, and, when Discover wrote them, `migration-preview.json` and the usage profiles in `$MIGRATION_DIR`. Do not scan code again, and do not read files outside `$MIGRATION_DIR` and this skill.

## Step 0: Plan

```bash
python3 <SKILL_BASE>/scripts/design-ai.py plan $MIGRATION_DIR
```

Read the JSON it prints. Do not redirect it to a file: this phase writes nothing outside `$MIGRATION_DIR`, and no temporary files.

On a non-zero exit, stop and tell the user:

| `error`                   | What to tell the user                                                                 |
| ------------------------- | ------------------------------------------------------------------------------------- |
| `preferences_not_found`   | Clarify has not finished; resume at Clarify.                                          |
| `preferences_not_ai_only` | `preferences.json` was not written by this skill's Clarify; re-run Clarify.           |
| `preferences_invalid`     | A `preferences.json` field has the wrong type or a value Clarify does not write; quote `detail` and re-run Clarify: choose Start fresh, or re-use the answers and re-answer the question Clarify Step 4 names. |
| `profile_*`               | The profile no longer validates; quote `detail` and re-run Discover.                  |
| `catalog_invalid`         | This skill's capability catalog is damaged; quote `detail` and reinstall the skill.   |
| any other value           | Quote `detail`.                                                                       |

On success the JSON has:

- `rows[]`: one entry per `design_blocks[]` row, in order, with `workload_id`, `model_id`, `provider`, `source_service`, `source_api`, `capability`, `capability_confidence`, `confidence_warning`, `fronted_by` (the workload's `gateway` in a 1.2 profile with workloads, otherwise every gateway that lists the model as an upstream), `mantle_requests` (the Clarify Q10.5 entries that apply to this workload, in policy order), and `mantle.lane`.
- `guides[]`: load every file listed, each with the Read tool. Do not copy, concatenate, or write them anywhere through the shell. Each is a vendored rubric or this skill's `references/vendored/ai/openai-on-bedrock.md`.
- `constraints`: the Clarify answers this phase reads, with each documented default filled in for a key Clarify did not write.
- `projection`: the profile's `ai_sources[]` and `gateways[]`. Copy them into `metadata` verbatim.
- `not_designed[]`: sources whose model was not observed. They get no row; name each in the summary and say Discover must record the model before it can be designed.
- `capability_gaps[]`: what the profile names that this skill's capability catalog (`references/vendored/ai/ai-capability-catalog.json`) does not support, each with `kind`, `provider`, `source_service`, `models`, `gateway`, `detail`, and the `workload_ids` it affects. A source gap (`provider_not_in_catalog`, `provider_not_supported`, `provider_no_adapter`, `source_service_not_supported`, `model_family_not_supported`) removes its workloads from `rows[]`: never design them, and name each in the summary as not moved by this assessment. A gateway gap (`gateway_not_supported`, `gateway_upstream_not_supported`) keeps its rows: name the gateway in `capability_gaps` of every `bedrock_models[]` row that serves an affected workload, and say its routing must be moved by hand.
- `tiered_strategy_required` and `quota_risk_floor`.

If `rows[]` is empty, write `aws-design-ai.json` with the required fields, empty arrays, and `halt: {"reason": "no observed model to design", "blocking": [...]}` naming each `not_designed[]` source with `kind: "model_not_observed"` and each source gap in `capability_gaps[]` with its own `kind`. Tell the user and stop.

## Step 1: Region and compliance

Read `constraints.target_region` and `constraints.compliance`.

1. Check every candidate Bedrock model with `aws___get_regional_availability` (AWS MCP Server) in the target Region, and set `metadata.regional_validation` to `"checked"`. If the call fails, use the static table in `ai-migration-guardrails.md` and set `"fallback_static"`.
2. A model the Region does not carry adds a `regional_warnings[]` entry `{service, target_region, nearest_available, impact}`. It does not block the design.
3. Apply compliance as hard filters before choosing models. Skip only `none`, `unknown`, or absent. `unknown` keeps the report caveat in the summary.

| Compliance       | Constraint                                                                                                                                                                                                   |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `hipaa`          | BAA-eligible Bedrock models only; verify each with `aws___search_documentation`. Invocation logs keep original content, so require KMS and restricted IAM on the log group. Prefer us-east-1 or us-west-2.   |
| `fedramp`        | GovCloud only (us-gov-east-1, us-gov-west-1); every candidate missing there gets a `regional_warnings[]` entry.                                                                                               |
| `gdpr`           | EU Regions only (eu-west-1, eu-central-1); `eu.` inference profiles or in-Region ids, never `global.` or another geography's profile. Exclude a candidate with no `eu.` profile.                              |
| `pci`            | No cardholder data in prompts without tokenization; CloudTrail on Bedrock calls; scoped IAM, never `bedrock:*`.                                                                                             |
| `soc2` / `ccpa`  | CloudTrail audit logging. CCPA adds a retention policy and a deletion workflow for logged content, and excludes models whose Status in `bedrock-pricing-cache.md` is `restricted` with a retention opt-in.   |

Every constraint that changed a model or Region is recorded in `regional_warnings[]` or in the row's `capability_gaps[]`, and the summary names each regime that shaped the design.

**AI-security posture.** On every Bedrock design — agentic or not — load `references/vendored/ai/ai-security-core.md` and, from the applied regime(s) and any data-sensitivity signal in `constraints`, derive the Bedrock security posture it defines: the Guardrail policy set (content filters, denied topics, managed-PII, contextual grounding), model-invocation logging with a customer-managed KMS key, network isolation via `bedrock-runtime` VPC interface endpoints, and least-privilege IAM that pins `bedrock:GuardrailIdentifier`. This posture is not a model or Region filter, so it adds no `regional_warnings[]` and no new design field; name it in the Step 8 summary, and Generate writes the concrete setup steps and their cost into the migration README. When compliance is `none`, `unknown`, or absent, recommend the baseline posture (a Guardrail for prompt-injection and PII plus invocation logging) as optional hardening rather than a requirement.

**Cross-region inference residency.** When `constraints.ai_regime` is high-risk (`eu_ai_act_tier: "high_risk"`), or compliance includes `gdpr` or `fedramp`, and a chosen target is an **out-of-boundary cross-region inference profile**, add a `regional_warnings[]` entry recommending an in-Region / single-Region profile (a prefix-less in-Region model id, or a geo profile kept inside the residency boundary). A geo profile already inside the regime's residency boundary is exempt and needs no entry: `eu.` under an EU regime (GDPR or EU AI Act high-risk) and `us-gov.` under FedRAMP stay in-boundary, while `global.`, `us.` and another geography's profile (`apac.`, `jp.`, …) leave it. This is why a GDPR design on `eu.` profiles — the only cross-Region form the `gdpr` row above allows — needs no residency warning on top of that rule. Write the entry's four fields the same way the compliance warnings do: `service` the Bedrock runtime (`bedrock-runtime`), `target_region` the Region the design chose, `nearest_available` the suggested in-Region model id (or "in-Region profile"), and `impact` a sentence that names the cross-region `aws_model_id`, says it routes requests outside a single Region, and states that EU AI Act high-risk / data-residency record-keeping favors single-Region processing. The check reads the word "residency" or "single-Region" in the entry's `service`/`impact`, so the `impact` must use one of those words. An out-of-boundary profile without a matching entry makes the design invalid, the same as the `gdpr`/`in_region_processing` rules; a single entry that names residency satisfies all of them.

## Step 2: Choose a target per row

Apply `bedrock-pricing-cache.md`'s target policy and the lifecycle restrictions in `ai-model-lifecycle.md` before every choice. A `restricted (…)` model is never chosen unless the user asks for that frontier model by name, and then its data-retention opt-in is stated in the same sentence.

A Claude target from any source follows the target contract for that model in `ai-anthropic-to-bedrock.md` (Opus 5.5, Haiku 5.5): carry its request, inference-profile, and tokenizer requirements into the row's rationale and `capability_gaps[]`.

1. **By capability:**

   | `capability`                                         | Target                                                                    |
   | ---------------------------------------------------- | ------------------------------------------------------------------------- |
   | `text_generation`, `structured_output`, `unknown`    | A text model, chosen by the order in item 2                                |
   | `embedding`                                          | Amazon Titan Text Embeddings V2                                           |
   | `image_generation`                                   | Stability AI: Stable Image Core or Stable Image Ultra, whichever is nearer the source's per-image price in `source-provider-pricing.md` (Core on a tie), and Core when that price is unknown; name the other as the candidate to test |
   | `speech_to_text`                                     | Amazon Transcribe: `target_aws_service: "transcribe"`, no `bedrock_models[]` row; Nova 2 Sonic only for speech-to-speech |
   | `text_to_speech`                                     | Amazon Polly: `target_aws_service: "polly"`, no `bedrock_models[]` row; Nova 2 Sonic only for speech-to-speech |

2. **Text models, by rule.** No Clarify answer chooses the model. Take the first line that applies, within the eligible pool, and write its name in the row's `selection_basis`:
   1. `same_model`: The same model on Bedrock, when it is eligible and the Region carries it.
   2. `same_vendor_tier`: otherwise the same vendor's model on Bedrock in the nearest tier, from the provider guide's tier table (`ai-openai-to-bedrock.md` Tier 1 Option A).
   3. `guide_nearest_price`: otherwise, among the Bedrock matches the provider guide's mapping tables list for that source model (`ai-gemini-to-bedrock.md` Gemini → Bedrock Model Mapping), the one nearest the source in blended price at 2 input tokens to 1 output token, and the cheaper one on a tie. A match the guide limits to a required feature (`Claude Sonnet 5 with extended thinking when thinking mode is required`) is taken when that feature is `true` in `integration.capabilities_summary` (`extended_thinking`, written by Discover), without a price comparison, and is left out of the comparison when it is not. Use the source's rate from `source-provider-pricing.md`, or the guide's row when it has none. A source with no row in any guide, or no known price, takes Claude Sonnet 5 and says that no price basis was available.
   4. `user_named`: a model the user asks for by name replaces lines 2 and 3 for that row. It never replaces line 1 unless the user says so.

   The target must take every input the row needs: `ai_vision`, and each capability that is `true` in `integration.capabilities_summary` for that workload, checked against `ai-model-lifecycle.md` Capability Constraints. When the model a line picks cannot, take the next model on that line that can, and say so in the rationale. When no model on any line can, keep the line's pick and record the input in the row's `capability_gaps[]`. For a workload that uses Bedrock Knowledge Bases, the target is a Claude or Nova model via Converse (`ai-openai-to-bedrock.md`).
3. **Provider guide:** use the guide for the row's `provider` (`openai`: `ai-openai-to-bedrock.md`; `anthropic`: `ai-anthropic-to-bedrock.md`; `google`: `ai-gemini-to-bedrock.md`). A row whose `fronted_by` lists `openrouter` also follows `ai-openrouter-to-bedrock.md`: map each upstream model separately and keep a direct call and a gateway call of the same provider as different rows. Read a guide's Volume-Based Recommendations by tier name (`low`, `medium`, `high`, `very_high`), with the per-month bounds in `references/vendored/ai/token-volume-tiers.json`, not the guide's per-day token figures.
4. **A choice made by rule is not a tested choice.** Do not ask the user to pick between options. On every row whose `selection_basis` is not `same_model`, the rationale says three things: which line of item 2 chose the model, that the choice was not tested on this workload, and which other candidates the provider guide names for that source (a cross-family option, a cheaper model) with their price difference. It then says that comparing the candidates on the application's own prompts is how to decide. An embedding, image, or speech row from item 1 has `selection_basis: "capability"`.
5. Treat a mapping as compatibility-guided, not 1:1 parity: every row with `model_change: true` needs prompt, tool-calling, and eval validation before cutover, stated in its rationale.
6. **Unverified input:** when the provider guide says to probe an input modality on Bedrock before committing to the chosen model (GPT-5.5 audio or video input, `ai-openai-to-bedrock.md` Migration Decision Framework), name that probe in the row's `capability_gaps[]`: the model, the input, and that it must be verified on Bedrock before cutover.

## Step 3: Endpoint and client API per row

`bedrock-runtime` is the default (`bedrock-endpoint-policy.md`). Use the row's `mantle.lane` from Step 0:

| `lane`              | Endpoint and what to write                                                                                                                                                                                                                                                                             |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `runtime`           | `bedrock-runtime`. Write `endpoint_assumption`.                                                                                                                                                                                                                                                        |
| `mantle`            | When the target keeps the source's protocol (a GPT target for an OpenAI source, a Claude target on the Messages API for an Anthropic source), use `mantle.mantle_path` with `mantle_selector` = `mantle.selector` and `mantle_requirement` copied from `mantle.requirement` field for field. Name `also_requested` selectors in the rationale. A cross-family target has no Mantle path: keep `bedrock-runtime` and disclose the selector as below. |
| `in_region_check`   | Mantle as above only when `bedrock-runtime` serves the target in that Region through a CRIS profile alone (the CRIS-only gate in `ai-openai-to-bedrock.md`). Otherwise `bedrock-runtime` with the in-Region model id; when no in-Region id exists there, add a `regional_warnings[]` entry.           |
| `api_conflict`      | The selector needs an API the source does not call: Responses for `background_inference`, `web_search`, and `server_side_tools`, Messages for `workspaces`. Ask the user: move the client to that API on Mantle (`mantle_openai_responses` or `mantle_messages`, with the matching `required_client_api`), or keep the source API on `bedrock-runtime` and disclose the selector. Never write a Mantle row on an API the selector cannot use. |
| `provider_mismatch` | `projects` on a non-OpenAI source or `workspaces` on a non-Anthropic source. Keep `bedrock-runtime`, disclose the selector, and tell the user to correct Q10.5.                                                                                                                                         |
| `no_mantle_path`    | Only OpenAI and Anthropic models have Mantle paths, embedding, image, and audio calls have none, and an Anthropic model has no Responses path for a Responses-only selector. Keep `bedrock-runtime` and disclose the selector.                                                                                                                                                  |
| `api_unknown`       | The source API is not recorded (a framework call, or a 1.0 profile). Ask the user which API the call uses, then apply the matching lane.                                                                                                                                                               |

- **Disclose** means: the row keeps `bedrock-runtime`, writes `endpoint_assumption`, and names the selector, its `source`, and its `evidence` in `capability_gaps[]` and the rationale. A recorded requirement is never dropped silently.
- **`mantle_only_model_or_api`** is never in Clarify. When the chosen model or API exists only on `bedrock-mantle` per `ai-openai-to-bedrock.md` and `openai-on-bedrock.md`, write the Mantle path for the source API with `mantle_requirement: {"workload_id": "<id>", "selector": "mantle_only_model_or_api", "source": "catalog", "evidence": "<catalog file and row>"}`.
- **`endpoint_assumption`** is exactly: `No Mantle-only requirement was recorded for <ids>; bedrock-runtime selected. If this workload needs background inference, server-side tools, Projects/Workspaces, or single-Region processing, re-run Clarify.`, where `<ids>` are the workload ids on that row, joined by a comma and a space, with no quotes or backticks.
- **`migration_path` and `required_client_api`:** a same-model GPT target on `bedrock-runtime` is `runtime_openai_cris` with a CRIS-prefixed id and the source's own API (`responses` or `chat_completions`); `converse` only when the workload needs a feature that `ai-openai-to-bedrock.md` lists on Converse alone for that model, such as Guardrails on GPT-5.x or GPT-6 Astra. GPT-6 Sol and GPT-6 Luna keep Responses or Chat Completions; GPT-6.1 Sol keeps Chat Completions, and a Responses source on GPT-6.1 Sol that needs Guardrails uses `converse`. An Anthropic SDK source is `runtime_messages` with `messages`. A cross-family text target is `converse` with `converse`. An embedding or image target is `direct` with `invoke`. A bare `openai.gpt-*` id is a Mantle id and never goes on a non-Mantle row.
- Two workloads with the same source model and target share one row only when they also share the `migration_path`, `required_client_api`, and `mantle_requirement`. Otherwise give each its own row, so no workload's API changes and no recorded requirement is dropped.

## Step 4: Assessment, price, and quota per row

1. **Price:** read the target's rate for the selected inference option from `bedrock-pricing-cache.md` and the guide, and the source's rate from `source-provider-pricing.md`. When `migration-preview.json` has measured spend for the source, cite it in the rationale. A rate the cache does not publish is `"unverified"`, never an estimate. Fill `source_provider_price`, `bedrock_price`, and `price_comparison`. Write each price as `<input>/<output> per 1M tokens`, `<rate> per 1M tokens` (an embedding), `<rate> per image`, or `unverified`, optionally followed by a note such as `(US Geo)`: Estimate reads these numbers.
2. **`honest_assessment`:** the same eligible model is `strong_migrate`, justified by zero behavior change and AWS commitments, not by an assumed saving. Otherwise: Bedrock cheaper is `strong_migrate`; within 25% is `moderate_migrate`; the source more than 25% cheaper is `weak_migrate`. `recommend_stay` needs a non-cost blocker in `honest_assessment_reason` (a Region with no suitable model, a Realtime API dependency, an Assistants feature with no Bedrock equivalent, or an unsupported API surface). The top-level `honest_assessment` is the weakest row value.
3. **`quota_risk`:** apply `bedrock-quotas.md` § Quota Risk Assessment and its Observed on-demand peak rule, reading the peaks from the usage profiles in `$MIGRATION_DIR`. When `quota_risk_floor` is `"high"`, every row is `"high"`. When `$MIGRATION_DIR/quota-check.json` exists, the quota check in `references/checks/quota-check.md` has compared the account's real Bedrock quotas with the measured peak, which those thresholds cannot. Do not read it by hand: run `python3 <SKILL_BASE>/scripts/quota-check.py $MIGRATION_DIR --raised-rows`. It lists the targets (`aws_model_id` and `endpoint`) the file measured as `increase_needed`, and lists none when the file belongs to another Region than this run's target Region (`reason: design_region_mismatch`), so a result from an earlier Region never changes this design. It can only raise `quota_risk`, never lower it: a row with the same `aws_model_id` and `endpoint` as a listed target (`bedrock-mantle` for a `mantle_` `migration_path`, else `bedrock-runtime`) is `"high"` and gets `quota_risk_basis` `"measured_quota_check"`; every other row, and every row when nothing is listed (a target `enough`, or `quota_region_mismatch`, `partly_measured`, `quota_not_found`, `burndown_unknown`, `quota_not_read`, `no_peak_measured`, none of which measures enough), keeps the result from the rules above, and the floor still holds. The check is offered after Design, so on the first pass this rule finds no file: a result that arrives later reaches the design only when a standalone run runs Design again (SKILL.md Step 0, Design again). In a host run the check writes `quota-check.json` in the host directory, not `$MIGRATION_DIR`, and a combined run has no Design-again route, so there the measured result goes into the host phase summary only; the written design and Estimate keep the `quota_risk` they had.
4. **`model_change`:** `false` only when the target is the source model itself.

## Step 5: Strategy and warnings

- **`tiered_strategy`:** when `tiered_strategy_required` is true, write the three-tier plan from the provider guide's volume section (roughly 60% simple traffic on a small model, 30% on a mid model, 10% on the frontier model) and note Intelligent Prompt Routing when the tiers stay in one model family. Otherwise `null`.
- **`multi_model_warnings[]`**, each `{type, message}`:
  - `embeddings_reindex`: an embedding row and a text row. Re-embed the whole vector store and check the index dimension before cutover.
  - `cascade_pair`: a small model (`*-mini`, `*-nano`, `*-lite`, Haiku) and a flagship model of the same provider. Test the replacement pair together.
  - `multi_model_tiered`: more than three distinct source models. Migrate and validate one at a time.
  - `image_separate`: an image row and a text row. Image quality needs human evaluation.
  - `speech_separate`: a speech row. It targets other AWS services with other pricing and APIs.

## Step 6: Architecture

- **`capability_mapping`:** for each capability that is `true` in `integration.capabilities_summary`, `{parity: "full" | "partial" | "none", notes}`. Batch and fine-tuning are `partial`; a capability no target serves is `none`. A 1.0 profile has no `integration`: map only what the rows show.
- **`code_migration`:** `primary_pattern` equals `integration.pattern` (`direct_sdk` for a 1.0 profile), `framework`, `files_to_modify[]` from the rows' `call_sites` (`[]` for a 1.0 profile), and `dependency_changes`. A row fronted by OpenRouter adds `openrouter_path`: `same_model_runtime` for a same-model `runtime_openai_cris` row, `same_model_mantle` for a Mantle row, `direct` for a cross-family row, or `litellm` / `keep_openrouter` when the user chose to keep a router.
- **`infrastructure`:** `[]`. This skill reads no infrastructure.
- **`services_to_migrate[]`:** one entry per source service, `{source_service, aws_service, effort, notes}`.
- **`agentic_design`:** when the profile has `agentic_profile`, `{"migration_approach": "undecided"}`: keep the framework and change only the model layer, and say in the summary that an AgentCore Harness or Strands design is not in this skill yet. Otherwise `null`.
- **`design_blocks[]`:** one per row, with the row's `workload_id`, `model_id`, `capability`, `capability_confidence`, and `confidence_warning` copied as given, exactly one of `target_bedrock_model` and `target_aws_service` set, and a rationale a customer can read.
- `metadata.bedrock_models_selected` lists each `target_bedrock_model` once.

## Step 7: Write and check

Write `$MIGRATION_DIR/aws-design-ai.json` with `phase: "design"`, `focus: "ai"`, `timestamp`, and `source_profile: "ai-workload-profile.json"`, then:

```bash
python3 <SKILL_BASE>/scripts/design-ai.py check $MIGRATION_DIR
```

Fix every reported `errors[]` entry and run the check again until it prints `"ok": true`. Do not complete Design while it fails. The check enforces the contract, the verbatim projection, the row order, the endpoint and client-API rules in Step 3, the weakest-row roll-up and the `recommend_stay` reason, the quota and warning rules above, and the Step 0 capability gaps (`unsupported_source_designed` for a design block the catalog does not support, `gateway_not_disclosed` for a row behind an unsupported gateway that does not name it). It cannot judge the model choice or the Step 4 price comparison, so those stay your responsibility.

## Step 8: Present the summary

In under 25 lines:

1. The overall assessment, flagged prominently when it is `weak_migrate` or `recommend_stay`, with the reason.
2. A table per row: source model, Bedrock target, how it was chosen (`selection_basis`, in words), endpoint (`bedrock-mantle (<selector>, <source>)` or `bedrock-runtime`), price comparison, assessment. Under the table, name each target that was chosen by rule and not tested, with the other candidates to compare.
3. The integration pattern and migration complexity.
4. Capability gaps, including every disclosed Mantle requirement, every `not_designed[]` source, and every `capability_gaps[]` entry from Step 0.
5. The compliance regimes applied, or the caveat when compliance was not confirmed, and the AI-security posture they imply (Guardrails, invocation logging + KMS, VPC endpoints, IAM `GuardrailIdentifier`) — noting the concrete setup steps and their cost land in the Generate migration README, and that those controls map to the NIST AI RMF functions (Govern / Map / Measure / Manage) and the ISO/IEC 42001 clauses in `references/vendored/ai/ai-security-core.md` Part 8. When the design added a cross-region residency `regional_warnings[]` entry (the residency gate above), name it here with its in-Region / single-Region mitigation. For each Bedrock target, add one line naming its **data-retention requirement**. A `restricted (Covered Model; aws_review …)` target (per its `ai-model-lifecycle.md` / `bedrock-pricing-cache.md` Status) requires the `aws_review` retention mode and cannot run under zero data retention (`none`) without a trusted-access-program exception. For any other target, do **not** assume it is ZDR-able: whether it can run under `none` is model-specific and authoritative only in `abuse-detection.html` (for example, most OpenAI models retain classifier-flagged traffic and reach `none` only via OpenAI ZDR enrollment, and GPT-6 Cyber cannot use ZDR at all). This is disclosure from the existing Status plus `abuse-detection.html`, not a new artifact field; see `references/vendored/ai/ai-security-core.md` § Data-retention posture (ZDR).
6. That Estimate runs next.
7. _(PROPOSED copy, pending sign-off — present this as a proposal, not an approved step.)_ An offer to start Bedrock model access now, because access is granted separately from quota and approval is not immediate: run the read-only Access check (§ Checks in `SKILL.md`; `references/checks/access-check.md`) on these targets to see which are reachable. Hand off to `bedrock-model-access-for-startups` only for the statuses a startup request addresses — `needs_explicit_enable` and `needs_first_use_form` (the latter also needs the Anthropic one-time use-case form for a Claude model earlier than Opus 4.7). For any other non-reachable status (`not_available_in_region`, `model_not_found`, `needs_mantle`, `needs_account_access`, `requested_pending`, `unknown`), follow the Access check's "After the check" guidance instead — a request cannot fix those (`needs_account_access` is an account-level hold that points to AWS Sales, not a startup request). This skill only reads availability — it never requests access and never submits an agreement. In a combined run (a `host-answers.json` is in the run directory), make this offer once: skip it when `host-answers.json` already records `access_offer.offered`, and when it is made the host records it (its Clarify/Estimate step runs `bma-handoff.py access-offer`).
